import asyncio
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.deps import get_services
from app.main import create_app
from tests.fakes import make_outline, make_request
from tests.memory import MemoryFiles, MemoryItems, MemoryJobs, MemoryProducts, MemoryStorage
from tests.test_auth import ALLOWED, SECRET, make_token

USER = str(uuid4())


@pytest.fixture
def ctx():
    settings = Settings(_env_file=None, supabase_jwt_secret=SECRET, allowed_emails=[ALLOWED])
    services = SimpleNamespace(
        products=MemoryProducts(),
        jobs=MemoryJobs(),
        files=MemoryFiles(),
        items=MemoryItems(),
        storage=MemoryStorage(),
        settings=settings,
    )
    request = make_request()
    product = services.products.add(
        user_id=USER,
        niche=request.niche,
        problem=request.problem.model_dump(),
        market="pt-BR",
        main_format="pdf_guide",
        template_id="minimal-clean",
        outline=make_outline().model_dump(mode="json"),
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_services] = lambda: services
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {make_token(sub=USER)}"
    return client, services, product


def test_save_outline_applies_rules(ctx) -> None:
    client, services, product = ctx
    outline = make_outline().model_dump(mode="json")
    outline["product_name"] = "Nome novo"
    assert client.put(f"/products/{product['id']}/outline", json=outline).status_code == 200
    assert product["title"] == "Nome novo"

    outline["order_bumps"] = outline["order_bumps"][:2]
    response = client.put(f"/products/{product['id']}/outline", json=outline)
    assert response.status_code == 422
    assert response.json()["detail"]["errors"]


def test_generate_enqueues_once(ctx) -> None:
    client, services, product = ctx
    response = client.post(f"/products/{product['id']}/generate")
    assert response.status_code == 202
    assert product["status"] == "generating"
    assert len(services.jobs.rows) == 1
    assert client.post(f"/products/{product['id']}/generate").status_code == 409


def test_other_users_product_is_404(ctx) -> None:
    client, _, product = ctx
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.post(f"/products/{product['id']}/generate").status_code == 404


def test_download_returns_signed_url_only_for_owner(ctx) -> None:
    client, services, product = ctx

    file = asyncio.run(
        services.files.add(
            product_id=product["id"],
            user_id=USER,
            item_id=None,
            file_type="zip",
            storage_path=f"{USER}/{product['id']}/x.zip",
            size=1,
        )
    )
    response = client.get(f"/files/{file['id']}/download")
    assert response.status_code == 200
    assert response.json()["url"].startswith("https://storage.test/")
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.get(f"/files/{file['id']}/download").status_code == 404


def test_mockups_of_the_cover_are_stored_and_signed(ctx) -> None:
    client, services, product = ctx
    response = client.post(f"/products/{product['id']}/mockups")
    assert response.status_code == 200
    urls = response.json()["urls"]
    assert set(urls) == {"book", "tablet", "phone", "bundle"}
    for kind, url in urls.items():
        path = f"{USER}/{product['id']}/mockups/{kind}.png"
        assert url.startswith(f"https://storage.test/{path}")
        assert services.storage.objects[path].startswith(b"\x89PNG")
    # repetirlo no duplica nada: reemplaza los mismos cuatro archivos
    assert client.post(f"/products/{product['id']}/mockups").status_code == 200
    assert len([p for p in services.storage.objects if "/mockups/" in p]) == 4


def test_mockups_are_only_for_the_owner_and_need_a_cover(ctx) -> None:
    client, services, product = ctx
    product["outline"] = None
    assert client.post(f"/products/{product['id']}/mockups").status_code == 422
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.post(f"/products/{product['id']}/mockups").status_code == 404


def test_templates_catalog_and_preview(ctx) -> None:
    client, _, _ = ctx
    templates = client.get("/templates").json()
    assert len(templates) >= 10
    response = client.get(f"/templates/{templates[0]['id']}/preview.png")
    assert response.status_code == 200 and response.content.startswith(b"\x89PNG")
    assert client.get("/templates/..%2F..%2Fetc/preview.png").status_code == 404


def test_hotmart_image_is_a_square_jpeg_with_and_without_the_name(ctx) -> None:
    client, services, product = ctx
    response = client.post(f"/products/{product['id']}/hotmart-image")
    assert response.status_code == 200
    urls = response.json()["urls"]
    assert set(urls) == {"title", "clean"}
    for variant, url in urls.items():
        path = f"{USER}/{product['id']}/hotmart/imagen-{variant}.jpg"
        assert url.startswith(f"https://storage.test/{path}")
        data = services.storage.objects[path]
        assert data.startswith(b"\xff\xd8")  # JPEG
        assert len(data) < 5 * 1024 * 1024  # tope de Hotmart
    product["outline"] = None
    assert client.post(f"/products/{product['id']}/hotmart-image").status_code == 422
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.post(f"/products/{product['id']}/hotmart-image").status_code == 404


def test_a_hotmart_image_can_become_the_product_card(ctx) -> None:
    client, services, product = ctx
    pid = product["id"]
    card = f"{USER}/{pid}/card.jpg"
    # sin imagen para Hotmart todavía no hay qué usar
    assert client.put(f"/products/{pid}/card-image", json={"variant": "clean"}).status_code == 422
    assert client.get("/products/card-images", params={"ids": pid}).json() == {"urls": {}}

    client.post(f"/products/{pid}/hotmart-image")
    response = client.put(f"/products/{pid}/card-image", json={"variant": "clean"})
    assert response.status_code == 200 and response.json()["url"].startswith(
        "https://storage.test/"
    )
    clean = services.storage.objects[f"{USER}/{pid}/hotmart/imagen-clean.jpg"]
    assert services.storage.objects[card] == clean  # es una copia
    other = str(uuid4())
    urls = client.get("/products/card-images", params={"ids": f"{pid},{other}"}).json()["urls"]
    assert set(urls) == {pid}
    assert client.put(f"/products/{pid}/card-image", json={"variant": "otra"}).status_code == 422
    assert client.get("/products/card-images", params={"ids": "no-es-un-id"}).status_code == 422

    assert client.delete(f"/products/{pid}/card-image").json() == {"url": None}
    assert card not in services.storage.objects

    # otro usuario no puede tocarla ni verla
    client.put(f"/products/{pid}/card-image", json={"variant": "title"})
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.put(f"/products/{pid}/card-image", json={"variant": "title"}).status_code == 404
    assert client.delete(f"/products/{pid}/card-image").status_code == 404
    assert client.get("/products/card-images", params={"ids": pid}).json() == {"urls": {}}


def test_saved_mockups_and_hotmart_images_are_listed_without_redrawing(ctx) -> None:
    client, services, product = ctx
    pid = product["id"]
    assert client.get(f"/products/{pid}/mockups").json() == {"urls": {}}
    assert client.get(f"/products/{pid}/hotmart-image").json() == {"urls": {}}
    client.post(f"/products/{pid}/mockups")
    client.post(f"/products/{pid}/hotmart-image")
    before = dict(services.storage.objects)
    assert set(client.get(f"/products/{pid}/mockups").json()["urls"]) == {
        "book",
        "tablet",
        "phone",
        "bundle",
    }
    assert set(client.get(f"/products/{pid}/hotmart-image").json()["urls"]) == {"title", "clean"}
    assert services.storage.objects == before  # leer no vuelve a dibujar ni a subir nada
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.get(f"/products/{pid}/mockups").status_code == 404
    assert client.get(f"/products/{pid}/hotmart-image").status_code == 404


def test_each_order_bump_has_a_hotmart_description_and_its_own_images(ctx) -> None:
    client, services, product = ctx
    pid = product["id"]
    response = client.get(f"/products/{pid}/order-bumps/hotmart")
    assert response.status_code == 200
    bumps = response.json()["bumps"]
    assert len(bumps) == len(product["outline"]["order_bumps"])
    for i, bump in enumerate(bumps):
        assert bump["order"] == i and bump["title"] == product["outline"]["order_bumps"][i]["title"]
        assert len(bump["description"]) >= 200 and bump["image_urls"] == {}

    made = client.post(f"/products/{pid}/order-bumps/1/hotmart-image")
    assert made.status_code == 200 and set(made.json()["urls"]) == {"title", "clean"}
    import io

    from PIL import Image as PILImage

    for variant in ("title", "clean"):
        data = services.storage.objects[f"{USER}/{pid}/hotmart/bump-1-{variant}.jpg"]
        image = PILImage.open(io.BytesIO(data))
        # lo que recomienda Hotmart para un order bump: JPG/PNG ≤ 5 MB, 600x600
        assert image.format == "JPEG" and image.size == (600, 600) and len(data) < 5 * 1024**2
    listed = client.get(f"/products/{pid}/order-bumps/hotmart").json()["bumps"]
    assert set(listed[1]["image_urls"]) == {"title", "clean"} and listed[0]["image_urls"] == {}

    assert client.post(f"/products/{pid}/order-bumps/9/hotmart-image").status_code == 404
    client.headers["Authorization"] = f"Bearer {make_token(sub=str(uuid4()))}"
    assert client.get(f"/products/{pid}/order-bumps/hotmart").status_code == 404
    assert client.post(f"/products/{pid}/order-bumps/0/hotmart-image").status_code == 404


def test_a_bump_image_shows_the_bump_itself_not_the_main_cover(ctx, monkeypatch) -> None:
    """Con archivos, la imagen del order bump sale de SUS páginas o de SU planilla (y sobre otro
    color que el principal); sin archivos, vuelve a la portada."""
    import io

    from openpyxl import Workbook
    from PIL import Image as PILImage

    import app.api.products as products_api
    from app.generators import bump_preview
    from app.generators.render import html_to_pdf

    client, services, product = ctx
    pid = product["id"]
    outline = products_api.PackageOutline.model_validate(product["outline"])
    items = asyncio.run(services.items.replace_from_outline(pid, USER, outline))
    bumps = [i for i in items if i["role"] == "order_bump"]

    pages = "".join(
        f"<section style='page-break-after:always;background:#{c}'><h1>Hoja {n}</h1></section>"
        for n, c in enumerate(("fff", "def", "fed", "efe"))
    )
    pdf = html_to_pdf(f"<html><body>{pages}</body></html>", services.settings.templates_dir)
    services.storage.objects[f"{USER}/{pid}/b0.pdf"] = pdf
    book = Workbook()
    sheet = book.active
    sheet.title = "Gastos"
    for row in (["Ítem", "Valor"], ["Copos", 4], ["Papel", 3], ["Total", "=SUM(B2:B3)"]):
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    services.storage.objects[f"{USER}/{pid}/b1.xlsx"] = buffer.getvalue()
    for item, kind, path in ((bumps[0], "pdf", "b0.pdf"), (bumps[1], "xlsx", "b1.xlsx")):
        asyncio.run(
            services.files.add(
                item_id=item["id"],
                product_id=pid,
                user_id=USER,
                file_type=kind,
                storage_path=f"{USER}/{pid}/{path}",
                size=1,
            )
        )

    shown: list[str] = []
    real_fan, real_window = bump_preview.page_fan, bump_preview.sheet_window
    covers: list[str] = []
    real_cover = products_api.cover_mockup

    def fan(pages):
        shown.append(f"fan:{len(pages)}")
        return real_fan(pages)

    def window(tabs, rows, template, fonts):
        shown.append(f"sheet:{tabs[0]}:{rows[-1]}")
        return real_window(tabs, rows, template, fonts)

    async def cover(*args, **kwargs):
        covers.append("cover")
        return await real_cover(*args, **kwargs)

    monkeypatch.setattr(bump_preview, "page_fan", fan)
    monkeypatch.setattr(bump_preview, "sheet_window", window)
    monkeypatch.setattr(products_api, "cover_mockup", cover)
    fronts: list[str] = []
    real_render, real_inside = products_api.render_mockup, bump_preview.inside_mockup

    def front(kind, *args, **kwargs):
        fronts.append(kind)
        return real_render(kind, *args, **kwargs)

    def inside(fan, book, share=0.62):
        fronts.append(f"inside:{share}")
        return real_inside(fan, book, share)

    monkeypatch.setattr(products_api, "render_mockup", front)
    monkeypatch.setattr(bump_preview, "inside_mockup", inside)
    for order in range(3):
        assert client.post(f"/products/{pid}/order-bumps/{order}/hotmart-image").status_code == 200
    # la fórmula no tiene valor calculado: la celda queda en blanco, nunca se inventa
    assert shown == ["fan:3", "sheet:Gastos:['Total', '']"]
    assert covers == ["cover"]  # el tercero no tiene archivos todavía
    # Delante de sus páginas va su libro con lomo y, delante de la planilla, su tablet.
    expected = []
    for bump in product["outline"]["order_bumps"][:2]:
        kind = "tablet" if bump["format"] in products_api.SCREEN_FORMATS else "book"
        expected += [kind, f"inside:{products_api.BUMP_PRODUCT_SHARE[kind]}"]
    assert fronts[:4] == expected

    # fondo distinto del principal
    jpg = services.storage.objects[f"{USER}/{pid}/hotmart/bump-0-clean.jpg"]
    corner = PILImage.open(io.BytesIO(jpg)).convert("RGB").getpixel((5, 5))
    main = services.storage.objects
    client.post(f"/products/{pid}/hotmart-image")
    main_corner = (
        PILImage.open(io.BytesIO(main[f"{USER}/{pid}/hotmart/imagen-clean.jpg"]))
        .convert("RGB")
        .getpixel((5, 5))
    )
    assert sum(abs(a - b) for a, b in zip(corner, main_corner, strict=True)) > 40


@pytest.mark.parametrize("code, expected", [(404, 422), (503, 503), (None, 503)])
def test_card_download_distinguishes_missing_from_transient(ctx, monkeypatch, code, expected):
    client, services, product = ctx
    pid = product["id"]
    card = f"{USER}/{pid}/card.jpg"
    services.storage.objects[card] = b"original"

    async def fail(self, path):
        if code is None:
            raise httpx.ReadTimeout("timeout")
        httpx.Response(
            code, request=httpx.Request("GET", "https://storage.test")
        ).raise_for_status()

    monkeypatch.setattr(MemoryStorage, "download", fail)
    response = client.put(f"/products/{pid}/card-image", json={"variant": "clean"})
    assert response.status_code == expected
    assert services.storage.objects[card] == b"original"

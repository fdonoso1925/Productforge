"""Fotos de ambiente: cada imagen de venta muestra una foto distinta y nunca la de la portada."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

from app.ads.images.router import RoutedImage
from app.pipeline.scene_photos import photos_path, scene_photo

COVER = {"scene": "letters on a table", "keywords": ["alphabet", "crayons"]}


class Router:
    def __init__(self) -> None:
        self.requests = []
        self.cover_id = "111"

    def active(self):
        return ["pixabay"]

    async def peek(self, *, user_id, request):
        return {"id": self.cover_id} if request.aspect == "16:9" and request.curate else None

    async def get(self, *, user_id, request):
        self.requests.append(request)
        n = len(self.requests)
        return RoutedImage(b"jpeg%d" % n, "pixabay", {"id": 200 + n}, "p")


class Storage:
    def __init__(self) -> None:
        self.objects = {}

    async def download(self, path):
        return self.objects[path]

    async def upload(self, path, data, mime):
        self.objects[path] = data


def product(bumps=2):
    return {
        "id": str(uuid4()),
        "niche": "alfabetização",
        "outline": {
            "main": {"title": "Kit", "promise": "p", "cover_photo": COVER},
            "order_bumps": [{"title": f"Bump {i}"} for i in range(bumps)],
        },
    }


def test_each_image_gets_a_different_photo_and_never_the_cover_one() -> None:
    router, storage = Router(), Storage()
    services = SimpleNamespace(ad_images=router, storage=storage)
    p, user = product(), uuid4()
    run = asyncio.run
    assert run(scene_photo(services, p, user, key="main")) == b"jpeg1"
    run(scene_photo(services, p, user, key="bump-0", role="order_bump", order=0))
    run(scene_photo(services, p, user, key="mockups"))
    first, bump, mockups = router.requests
    assert first.aspect == "1:1" and first.curate and first.exclude == ("111",)
    assert set(bump.exclude) == {"111", "201"}  # sin escena propia: la del principal, otra foto
    assert set(mockups.exclude) == {"111", "201", "202"}
    used = json.loads(storage.objects[photos_path(user, p["id"])])
    assert used == {"main": "201", "bump-0": "202", "mockups": "203"}
    # Volver a crear la del principal no se excluye a sí misma.
    run(scene_photo(services, p, user, key="main"))
    assert set(router.requests[-1].exclude) == {"111", "202", "203"}


def test_without_provider_or_scene_there_is_no_photo() -> None:
    storage = Storage()
    off = SimpleNamespace(ad_images=None, storage=storage)
    assert asyncio.run(scene_photo(off, product(), uuid4(), key="main")) is None
    p = product()
    p["outline"]["main"].pop("cover_photo")
    on = SimpleNamespace(ad_images=Router(), storage=storage)
    assert asyncio.run(scene_photo(on, p, uuid4(), key="main")) is None


def test_images_made_at_the_same_time_still_get_different_photos() -> None:
    router, storage = Router(), Storage()
    services = SimpleNamespace(ad_images=router, storage=storage)
    p, user = product(3), uuid4()

    async def all_at_once():
        await asyncio.gather(
            scene_photo(services, p, user, key="main"),
            *[
                scene_photo(services, p, user, key=f"bump-{i}", role="order_bump", order=i)
                for i in range(3)
            ],
        )

    asyncio.run(all_at_once())
    used = json.loads(storage.objects[photos_path(user, p["id"])])
    assert len(used) == 4 and len(set(used.values())) == 4
    for i, request in enumerate(router.requests):
        assert len(request.exclude) == 1 + i  # la portada + las que ya se eligieron

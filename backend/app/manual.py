"""Paquetes escritos por Claude Code sin gastar créditos de la API (skill `producto-sin-api`).

El contenido lo escribe Claude en la conversación siguiendo EXACTAMENTE los mismos prompts, schemas
y reglas que usa el motor (`ContentService`): `prompt` imprime lo que la API recibiría y `check`
aplica las mismas validaciones. Después `create` / `put` guardan todo en las columnas de siempre y
`build` lanza la generación normal, que al encontrar el contenido guardado solo maqueta (la lógica
de «retomar en la etapa pendiente»): PDF/EPUB/XLSX…, ficha comercial, ZIP y Drive, sin IA. Las fotos
se eligen por etiquetas (`payload.manual`: sin el curador con IA) y no hay editor jefe automático:
Claude revisa las páginas con `preview`.

Uso (desde `backend/`, un solo usuario: el dueño del producto más reciente, o `--user`):

    uv run python -m app.manual prompt problems --market pt-BR --niche "…" [--reference ref.json]
    uv run python -m app.manual check problems problems.json --market pt-BR --niche "…"
    uv run python -m app.manual prompt outline --request request.json
    uv run python -m app.manual check outline outline.json --request request.json
    uv run python -m app.manual create --request request.json --outline outline.json --template ID
    uv run python -m app.manual prompt item --product ID --role main --order 0
    uv run python -m app.manual check item pieza.json --product ID --role main --order 0
    uv run python -m app.manual preview pieza.json --product ID --role main --order 0 --out DIR
    uv run python -m app.manual put item pieza.json --product ID --role main --order 0
    uv run python -m app.manual prompt commercial --product ID
    uv run python -m app.manual put commercial ficha.json --product ID
    uv run python -m app.manual status --product ID
    uv run python -m app.manual build --product ID
    uv run python -m app.manual rerender --product ID --role main --order 0   # tras corregir

Solo para uso local: usa la service role de `backend/.env`.
"""

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.content.engines import ContentService, EngineConfig
from app.content.prompts import PromptLibrary, wrap_user_data
from app.content.schemas import PackageOutline, PackageRequest, SalesReference
from app.pipeline.package import PackageBuilder, content_hash, package_request, review_pages
from app.templates_engine.model import list_templates

ROLES = ("main", "order_bump", "bonus")


class Captured(Exception):
    def __init__(self, call: dict) -> None:
        super().__init__("captured")
        self.call = call


class Recorder(ContentService):
    """El motor real, pero en vez de llamar a la IA entrega la llamada que habría hecho."""

    async def _call(self, **kwargs: Any) -> Any:  # type: ignore[override]
        raise Captured(kwargs)


def recorder(settings: Settings) -> Recorder:
    return Recorder(
        llm=None,  # type: ignore[arg-type]
        prompts=PromptLibrary(settings.prompts_dir),
        usage=None,  # type: ignore[arg-type]
        config=EngineConfig(model_outline="manual", model_content="manual"),
    )


async def capture(coro: Any) -> dict:
    try:
        await coro
    except Captured as call:
        return call.call
    raise RuntimeError("el motor no hizo ninguna llamada")


def prompt_text(service: Recorder, call: dict) -> str:
    """Lo mismo que recibiría la IA: system prompt, tarea + datos delimitados y el schema."""
    system = call.get("system") or service.prompts.system(call["market"])
    user = f"{call['task']}\n\n{wrap_user_data(call['market'], call['data'])}"
    schema = json.dumps(call["schema"].model_json_schema(), ensure_ascii=False, indent=1)
    return (
        f"===== SYSTEM =====\n{system}\n\n===== TAREA Y DATOS =====\n{user}\n\n"
        f"===== SCHEMA DE SALIDA ({call['schema'].__name__}, JSON) =====\n{schema}\n"
    )


def errors_for(call: dict, raw: Any) -> tuple[BaseModel | None, list[str]]:
    """Mismas validaciones que el motor: schema Pydantic y después las reglas de negocio."""
    try:
        parsed = call["schema"].model_validate(raw)
    except ValidationError as exc:
        return None, [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:30]]
    return parsed, list(call["check"](parsed))


def save(path: str, data: bytes) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def load(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ───────────────────────────── contexto ─────────────────────────────


class Context:
    def __init__(self, settings: Settings) -> None:
        from app.deps import build_services

        self.settings = settings
        self.services = build_services(settings)
        self.deps = self.services.pipeline()
        self.db = self.deps.products._db

    async def user_id(self, given: str | None) -> UUID:
        if given:
            return UUID(given)
        rows = await self.db.select(
            "products", select="user_id", order="created_at.desc", limit="1"
        )
        if not rows:
            sys.exit("No hay productos: pasa --user con el id del usuario.")
        return UUID(rows[0]["user_id"])

    async def product(self, product_id: str) -> dict:
        rows = await self.db.select("products", id=f"eq.{product_id}", select="user_id")
        if not rows:
            sys.exit(f"No existe el producto {product_id}.")
        return await self.deps.products.get(UUID(product_id), UUID(rows[0]["user_id"]))

    def builder(self, product: dict) -> PackageBuilder:
        job = {
            "id": str(uuid.uuid4()),  # no existe: el avance de la vista previa no se guarda
            "user_id": product["user_id"],
            "product_id": product["id"],
            "payload": {"manual": True},
        }
        return PackageBuilder(self.deps, job, product)

    async def row(self, product: dict, role: str, order: int) -> dict:
        rows = await self.deps.items.list_for_product(UUID(product["id"]))
        for row in rows:
            if row["role"] == role and row["order"] == order:
                return row
        sys.exit(f"El producto no tiene la pieza {role} #{order}.")


def request_from(path: str) -> PackageRequest:
    return PackageRequest.model_validate(load(path))


# ───────────────────────────── llamadas del motor ─────────────────────────────


async def item_call(ctx: Context, service: Recorder, args: argparse.Namespace) -> dict:
    product = await ctx.product(args.product)
    builder = ctx.builder(product)
    item = builder.slot(args.role, args.order)
    return await capture(
        service.generate_item(
            user_id=UUID(product["user_id"]),
            product_id=UUID(product["id"]),
            request=package_request(product),
            outline=builder.outline,
            item=item,
        )
    )


async def engine_call(ctx: Context | None, service: Recorder, args: argparse.Namespace) -> dict:
    user = uuid.uuid4()
    if args.kind == "problems":
        reference = SalesReference.model_validate(load(args.reference)) if args.reference else None
        return await capture(
            service.propose_problems(
                user_id=user, niche=args.niche, market=args.market, reference=reference
            )
        )
    if args.kind == "outline":
        return await capture(
            service.build_outline(user_id=user, request=request_from(args.request))
        )
    assert ctx is not None
    if args.kind == "item":
        return await item_call(ctx, service, args)
    product = await ctx.product(args.product)
    return await capture(
        service.commercial_sheet(
            user_id=user,
            product_id=UUID(product["id"]),
            request=package_request(product),
            outline=PackageOutline.model_validate(product["outline"]),
        )
    )


def needs_db(kind: str) -> bool:
    return kind in ("item", "commercial")


# ───────────────────────────── comandos ─────────────────────────────


async def cmd_prompt(args: argparse.Namespace, settings: Settings) -> None:
    service = recorder(settings)
    ctx = Context(settings) if needs_db(args.kind) else None
    call = await engine_call(ctx, service, args)
    text = prompt_text(service, call)
    if args.out:
        save(args.out, text.encode())
        print(f"Prompt en {args.out} ({len(text)} caracteres).")
    else:
        print(text)


async def cmd_check(args: argparse.Namespace, settings: Settings) -> int:
    service = recorder(settings)
    ctx = Context(settings) if needs_db(args.kind) else None
    call = await engine_call(ctx, service, args)
    _, errors = errors_for(call, load(args.file))
    if errors:
        print(f"NO cumple ({len(errors)}):")
        for e in errors:
            print(f"- {e}")
        return 1
    print("OK: cumple el schema y las reglas.")
    return 0


async def cmd_create(args: argparse.Namespace, settings: Settings) -> None:
    service = recorder(settings)
    request = request_from(args.request)
    call = await capture(service.build_outline(user_id=uuid.uuid4(), request=request))
    outline, errors = errors_for(call, load(args.outline))
    if errors or outline is None:
        sys.exit("El outline no cumple:\n" + "\n".join(f"- {e}" for e in errors))
    if args.template not in {t.id for t in list_templates(settings.templates_dir)}:
        sys.exit(f"No existe la plantilla «{args.template}».")
    ctx = Context(settings)
    user = await ctx.user_id(args.user)
    product_id = await ctx.deps.products.create_with_outline(
        user_id=user,
        request=request,
        template_id=args.template,
        outline=outline,  # type: ignore[arg-type]
        prompt_version=f"{service.prompts.version}+manual",
        cover={"art": args.cover_art, "image_id": None},
    )
    await ctx.deps.items.replace_from_outline(product_id, user, outline)  # type: ignore[arg-type]
    print(f"Producto creado: {product_id}")


async def cmd_put(args: argparse.Namespace, settings: Settings) -> int:
    ctx, service = Context(settings), recorder(settings)
    product = await ctx.product(args.product)
    call = await engine_call(ctx, service, args)
    parsed, errors = errors_for(call, load(args.file))
    if errors or parsed is None:
        print("No se guardó; no cumple:\n" + "\n".join(f"- {e}" for e in errors))
        return 1
    if args.kind == "commercial":
        await ctx.deps.products.update(
            UUID(product["id"]), commercial=parsed.model_dump(mode="json")
        )
    else:
        row = await ctx.row(product, args.role, args.order)
        await ctx.deps.items.update(
            row["id"], content=parsed.model_dump(mode="json"), content_hash=content_hash(parsed)
        )
    print("Guardado.")
    return 0


async def cmd_preview(args: argparse.Namespace, settings: Settings) -> int:
    """Maqueta la pieza en local (no sube nada) y deja el PDF y las páginas que miraría el
    editor jefe, para revisarlas a ojo antes de guardar."""
    ctx, service = Context(settings), recorder(settings)
    args.kind = "item"
    product = await ctx.product(args.product)
    call = await item_call(ctx, service, args)
    parsed, errors = errors_for(call, load(args.file))
    if parsed is None:
        print("No cumple el schema:\n" + "\n".join(f"- {e}" for e in errors))
        return 1
    if errors:
        print(
            "Ojo, no cumple las reglas (igual se maqueta):\n" + "\n".join(f"- {e}" for e in errors)
        )
    builder = ctx.builder(product)
    row = await ctx.row(product, args.role, args.order)
    files = await builder.render_files(row, builder.slot(args.role, args.order), parsed)
    for f in files:
        print(f"{save(f'{args.out}/{f.filename}', f.content)} ({len(f.content) // 1024} KB)")
    pdf = next((f for f in files if f.file_type == "pdf"), None)
    if pdf:
        for n, png in enumerate(review_pages(pdf.content)):
            save(f"{args.out}/revision-{n}.png", png)
        print(f"Páginas para revisar: {args.out}/revision-*.png")
    return 0


async def cmd_status(args: argparse.Namespace, settings: Settings) -> None:
    ctx = Context(settings)
    product = await ctx.product(args.product)
    print(f"{product['title']} · {product['market']} · {product['status']}")
    for row in await ctx.deps.items.list_for_product(UUID(product["id"])):
        mark = "listo" if row.get("content") else "FALTA"
        print(f"  {row['role']:<10} #{row['order']} {row['format']:<16} {mark:<6} {row['title']}")
    print(f"  ficha comercial: {'lista' if product.get('commercial') else 'FALTA'}")


async def cmd_build(args: argparse.Namespace, settings: Settings) -> int:
    ctx = Context(settings)
    product = await ctx.product(args.product)
    rows = await ctx.deps.items.list_for_product(UUID(product["id"]))
    missing = [f"{r['role']} #{r['order']}" for r in rows if not r.get("content")]
    if not product.get("commercial"):
        missing.append("ficha comercial")
    if missing:
        # Sin esto el pipeline llamaría a la IA para lo que falta.
        print("Falta contenido (el build no gasta IA, así que no arranca):", ", ".join(missing))
        return 1
    if await ctx.deps.jobs.active_for_product(UUID(product["id"])):
        print("Ya hay un trabajo en curso para este producto.")
        return 1
    job = await ctx.deps.jobs.enqueue(
        product_id=UUID(product["id"]),
        user_id=UUID(product["user_id"]),
        kind="generate",
        payload={"manual": True},
    )
    await ctx.deps.products.update(UUID(product["id"]), status="generating")
    print(f"Maquetando (job {job['id']}). El worker del backend lo toma; míralo en la app.")
    return 0


async def cmd_rerender(args: argparse.Namespace, settings: Settings) -> int:
    """Vuelve a maquetar UNA pieza de un paquete ya listo con su contenido guardado (tras un
    `put item` con correcciones) y rehace el ZIP. Mismo camino que `run_regenerate_item`, sin IA."""
    ctx = Context(settings)
    product = await ctx.product(args.product)
    if await ctx.deps.jobs.active_for_product(UUID(product["id"])):
        print("Ya hay un trabajo en curso para este producto.")
        return 1
    row = await ctx.row(product, args.role, args.order)
    if not row.get("content"):
        print("La pieza no tiene contenido guardado (usa `put item` primero).")
        return 1
    builder = ctx.builder(product)
    await builder.start([row])
    files = await builder.produce(row, "rerender")
    old = [
        f
        for f in await ctx.deps.files.list_for_product(UUID(product["id"]))
        if f.get("product_item_id") == row["id"]
    ]
    await builder.drop_files(old)
    await ctx.deps.storage.delete([f["storage_path"] for f in old])
    await builder.store_item_files(row, files)
    await ctx.deps.items.update(row["id"], status="ready")
    await builder.rebuild_zip()
    await builder.finish()
    print("Re-maquetada:", ", ".join(f.filename for f in files))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.manual", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)

    def kind_args(q: argparse.ArgumentParser) -> None:
        q.add_argument("--market", choices=["pt-BR", "es-LATAM"])
        q.add_argument("--niche")
        q.add_argument("--reference", help="SalesReference en JSON (opcional, problemas)")
        q.add_argument("--request", help="PackageRequest en JSON (outline)")
        q.add_argument("--product")
        q.add_argument("--role", choices=ROLES, default="main")
        q.add_argument("--order", type=int, default=0)

    q = sub.add_parser("prompt", help="lo que recibiría la IA")
    q.add_argument("kind", choices=["problems", "outline", "item", "commercial"])
    q.add_argument("--out")
    kind_args(q)
    for name in ("check", "put"):
        q = sub.add_parser(name)
        q.add_argument(
            "kind",
            choices=["problems", "outline", "item", "commercial"]
            if name == "check"
            else ["item", "commercial"],
        )
        q.add_argument("file")
        kind_args(q)
    q = sub.add_parser("preview")
    q.add_argument("file")
    q.add_argument("--out", required=True)
    kind_args(q)
    q = sub.add_parser("create")
    q.add_argument("--request", required=True)
    q.add_argument("--outline", required=True)
    q.add_argument("--template", required=True)
    q.add_argument("--cover-art", default="auto")
    q.add_argument("--user")
    for name in ("status", "build"):
        q = sub.add_parser(name)
        q.add_argument("--product", required=True)
    q = sub.add_parser("rerender")
    kind_args(q)
    return p


COMMANDS = {
    "prompt": cmd_prompt,
    "check": cmd_check,
    "create": cmd_create,
    "put": cmd_put,
    "preview": cmd_preview,
    "status": cmd_status,
    "build": cmd_build,
    "rerender": cmd_rerender,
}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    result = asyncio.run(COMMANDS[args.command](args, Settings()))
    return int(result or 0)


if __name__ == "__main__":
    sys.exit(main())

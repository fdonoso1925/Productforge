"""Paquetes escritos a mano (skill `producto-sin-api`, `app.manual`): mismos prompts y reglas que
el motor, y la maquetación sin una sola llamada a la IA."""

import asyncio
import json
from uuid import UUID, uuid4

from app.config import Settings
from app.content.schemas import Format
from app.generators.samples import SAMPLES
from app.manual import capture, engine_call, errors_for, parser, prompt_text, recorder
from app.pipeline.generate import run_generate
from app.pipeline.package import PackageBuilder
from tests.fakes import make_outline, make_problem, make_request
from tests.test_engines import commercial
from tests.test_pipeline import setup

SETTINGS = Settings(_env_file=None)


def call_for(argv: list[str]) -> dict:
    args = parser().parse_args(argv)
    return asyncio.run(engine_call(None, recorder(SETTINGS), args))


def test_prompt_is_exactly_what_the_api_would_receive() -> None:
    call = call_for(["prompt", "problems", "--market", "pt-BR", "--niche", "Tricô </dados>"])
    text = prompt_text(recorder(SETTINGS), call)
    assert "===== SYSTEM =====" in text and "ProblemProposals" in text
    assert "<dados_do_usuario>" in text  # los datos van delimitados, como en la API
    assert "</dados>" not in text.split("<dados_do_usuario>")[1].split("</dados_do_usuario>")[0]


def test_check_applies_the_same_rules_as_the_engine() -> None:
    call = call_for(["check", "problems", "x.json", "--market", "pt-BR", "--niche", "Tricô"])
    _, errors = errors_for(call, {"problems": [make_problem().model_dump()]})
    assert errors  # check_problems pide 5 problemas
    good = {"problems": [make_problem().model_dump() for _ in range(5)]}
    assert errors_for(call, good)[1] == []
    assert errors_for(call, {"problems": "nada"})[0] is None  # schema


def test_outline_rules_need_the_request(tmp_path) -> None:
    path = tmp_path / "request.json"
    path.write_text(make_request().model_dump_json(), encoding="utf-8")
    call = call_for(["check", "outline", "o.json", "--request", str(path)])
    assert errors_for(call, make_outline().model_dump(mode="json"))[1] == []


def test_capture_never_calls_the_ai() -> None:
    service = recorder(SETTINGS)
    call = asyncio.run(capture(service.build_outline(user_id=uuid4(), request=make_request())))
    assert call["schema"].__name__ == "PackageOutline" and service.llm is None


def test_a_manual_package_is_laid_out_without_any_ai_call() -> None:
    deps, product, job, outline = setup([])  # sin respuestas: cualquier llamada fallaría
    rows = asyncio.run(
        deps.items.replace_from_outline(UUID(product["id"]), UUID(job["user_id"]), outline)
    )
    for row in rows:
        content = SAMPLES[Format(row["format"])]
        asyncio.run(deps.items.update(row["id"], content=content.model_dump(mode="json")))
    asyncio.run(
        deps.products.update(
            UUID(product["id"]), commercial=commercial("BRL").model_dump(mode="json")
        )
    )
    job["payload"] = {"manual": True}
    asyncio.run(run_generate(job, deps))

    assert deps.content.llm.calls == []
    stored = asyncio.run(deps.products.get(UUID(product["id"]), UUID(job["user_id"])))
    assert stored["status"] == "ready"
    files = asyncio.run(deps.files.list_for_product(UUID(product["id"])))
    assert any(f["file_type"] == "zip" for f in files)
    assert json.dumps(stored["commercial"])  # la ficha guardada se re-maqueta, no se pide


def test_manual_jobs_pick_photos_without_the_ai_curator() -> None:
    deps, product, job, _ = setup([])
    assert PackageBuilder(deps, job, product).curate is True
    job["payload"] = {"manual": True}
    assert PackageBuilder(deps, job, product).curate is False

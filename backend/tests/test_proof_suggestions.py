"""Pruebas sugeridas del paquete: cifras reales contadas, aprobar o descartar, nunca testimonio."""

from uuid import uuid4

from app.ads import rules
from app.ads.proof_suggestions import package_suggestions, parse_dismissed, pending
from app.ads.schemas import AdProof
from tests.test_api_ads import AdsWorld


def item(role: str, order: int, fmt: str, content: dict) -> dict:
    return {
        "id": str(uuid4()),
        "role": role,
        "order": order,
        "format": fmt,
        "content": content,
    }


KIT = [
    item("main", 0, "printable", {"pages": [{}] * 60}),
    item("order_bump", 0, "pdf_guide", {"chapters": [{}] * 9}),  # se compra aparte: no cuenta
    item("bonus", 0, "checklist", {"groups": [{"items": [{}] * 20}, {"items": [{}] * 27}]}),
    item("bonus", 1, "pdf_guide", {"chapters": [{}] * 7}),
    item("bonus", 2, "planner", {"days": [{}] * 2}),  # muy poco para impresionar: no se ofrece
]


def test_counts_real_content_and_skips_order_bumps_and_tiny_numbers() -> None:
    texts = [s.text for s in package_suggestions("pt-BR", KIT)]
    assert texts == [
        "60 folhas prontas para imprimir",
        "Bônus: checklist com 47 itens",
        "Bônus: guia com 7 capítulos",
        "3 bônus incluídos na compra",
        "Pacote com 4 materiais",
    ]
    assert "Guía con 9 capítulos" not in [s.text for s in package_suggestions("es-LATAM", KIT)]
    assert all(s.kind == "stat" for s in package_suggestions("es-LATAM", KIT))


def test_approved_and_dismissed_are_not_offered_again() -> None:
    suggestions = package_suggestions("pt-BR", KIT)
    approved = [{"text": "60 folhas prontas para imprimir"}]
    dismissed = parse_dismissed(b'["Pacote com 4 materiais", 3]')
    left = [s.text for s in pending(suggestions, approved, dismissed)]
    assert "60 folhas prontas para imprimir" not in left and "Pacote com 4 materiais" not in left
    assert len(left) == 3
    assert parse_dismissed(b"no es json") == set()


def test_a_number_from_the_package_is_never_quoted_as_a_testimonial() -> None:
    stat = AdProof(id="p1", kind="stat", text="60 folhas prontas para imprimir")
    draft = type("D", (), {"proof_id": "p1", "image": None})()
    errors = rules.check_testimonial(draft, [stat])
    assert errors and "testimonial" in errors[0]


def test_api_suggests_approves_and_dismisses_per_product() -> None:
    w = AdsWorld()
    pid = w.product["id"]
    for row in KIT:
        w.items.rows[row["id"]] = {**row, "product_id": pid}
    w.products.rows[pid]["market"] = "pt-BR"

    first = w.client.get(f"/ads/proofs/suggestions?product_id={pid}").json()
    assert len(first) == 5
    added = w.client.post(
        "/ads/proofs", json={"kind": "stat", "text": first[0]["text"], "product_id": pid}
    )
    assert added.status_code == 201
    dismissed = w.client.post(
        "/ads/proofs/suggestions/dismiss", json={"product_id": pid, "text": first[1]["text"]}
    )
    assert dismissed.status_code == 204
    left = [s["text"] for s in w.client.get(f"/ads/proofs/suggestions?product_id={pid}").json()]
    assert first[0]["text"] not in left and first[1]["text"] not in left and len(left) == 3

    stranger = w.as_user(str(uuid4()))
    assert (
        w.client.get(f"/ads/proofs/suggestions?product_id={pid}", headers=stranger).status_code
        == 404
    )
    assert (
        w.client.post(
            "/ads/proofs/suggestions/dismiss",
            json={"product_id": pid, "text": "algo ajeno"},
            headers=stranger,
        ).status_code
        == 404
    )

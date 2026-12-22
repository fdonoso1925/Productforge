"""Pruebas sugeridas a partir del paquete: datos REALES del producto, contados en su contenido.

Sin IA: cada cifra sale de contar lo que de verdad trae cada pieza (hojas, capítulos, ítems,
fases, días, modelos…) y cuántos bonus incluye la compra. Los order bumps no cuentan: se compran
aparte. El usuario aprueba (entra a `ad_proofs` como `stat`) o descarta cada sugerencia; las
descartadas se guardan por producto en Storage para no volver a ofrecerlas.

Son datos, no prueba social: nunca se citan como testimonio (la plantilla testimonial solo acepta
pruebas de tipo `testimonial`).
"""

import json
from typing import Any

from pydantic import BaseModel

from app.content.schemas import Market

TEXTS: dict[str, dict[str, str]] = {
    "pt-BR": {
        "printable_main": "{n} folhas prontas para imprimir",
        "printable_bonus": "Bônus com {n} folhas extras para imprimir",
        "chapters": "Guia com {n} capítulos",
        "checklist": "Checklist com {n} itens",
        "blueprint": "Plano em {n} fases passo a passo",
        "planner": "Planner de {n} dias",
        "sheet": "Planilha com {n} abas prontas",
        "swipe": "{n} modelos prontos para usar",
        "documents": "{n} modelos editáveis",
        "slides": "Apresentação editável com {n} slides",
        "mind_map": "Mapa mental com {n} ramos",
        "bonuses_one": "1 bônus incluído na compra",
        "bonuses": "{n} bônus incluídos na compra",
        "package": "Pacote com {n} materiais",
        "bonus_prefix": "Bônus: ",
    },
    "es-LATAM": {
        "printable_main": "{n} hojas listas para imprimir",
        "printable_bonus": "Bono con {n} hojas extra para imprimir",
        "chapters": "Guía con {n} capítulos",
        "checklist": "Checklist con {n} ítems",
        "blueprint": "Plan en {n} fases paso a paso",
        "planner": "Planner de {n} días",
        "sheet": "Planilla con {n} pestañas listas",
        "swipe": "{n} modelos listos para usar",
        "documents": "{n} plantillas editables",
        "slides": "Presentación editable con {n} diapositivas",
        "mind_map": "Mapa mental con {n} ramas",
        "bonuses_one": "1 bono incluido en la compra",
        "bonuses": "{n} bonos incluidos en la compra",
        "package": "Paquete con {n} materiales",
        "bonus_prefix": "Bono: ",
    },
}

MIN_COUNT = 3  # «2 capítulos» no impresiona ni sostiene nada: no se sugiere


class ProofSuggestion(BaseModel):
    key: str  # estable: rol, orden y qué se contó
    kind: str = "stat"
    text: str


def _len(content: dict, field: str) -> int:
    value = content.get(field)
    return len(value) if isinstance(value, list) else 0


def _nested(content: dict, outer: str, inner: str) -> int:
    return sum(_len(g, inner) for g in content.get(outer) or [] if isinstance(g, dict))


def item_count(fmt: str, content: dict) -> tuple[str, int] | None:
    """Qué contar en cada formato y cuánto hay. None si el formato no da una cifra útil."""
    match fmt:
        case "printable":
            return "printable", _len(content, "pages")
        case "pdf_guide" | "epub":
            return "chapters", _len(content, "chapters")
        case "checklist":
            return "checklist", _nested(content, "groups", "items")
        case "blueprint":
            return "blueprint", _len(content, "phases")
        case "planner":
            return "planner", _len(content, "days")
        case "sheet":
            return "sheet", _len(content, "tabs")
        case "swipe_file":
            return "swipe", _nested(content, "categories", "entries")
        case "editable_template":
            if _len(content, "slides"):
                return "slides", _len(content, "slides")
            return "documents", _len(content, "documents")
        case "mind_map":
            return "mind_map", _len(content, "branches")
    return None


def package_suggestions(market: Market | str, items: list[dict[str, Any]]) -> list[ProofSuggestion]:
    """Las cifras reales del paquete: el principal, cada bonus y cuántos bonus trae la compra."""
    texts = TEXTS.get(str(market), TEXTS["es-LATAM"])
    out: list[ProofSuggestion] = []
    included = [i for i in items if i.get("role") in ("main", "bonus") and i.get("content")]
    for item in sorted(included, key=lambda i: (i["role"] != "main", i.get("order", 0))):
        counted = item_count(item.get("format", ""), item["content"])
        if counted is None or counted[1] < MIN_COUNT:
            continue
        what, n = counted
        if what == "printable":
            what = "printable_main" if item["role"] == "main" else "printable_bonus"
        text = texts[what].format(n=n)
        if item["role"] == "bonus" and what != "printable_bonus":
            text = texts["bonus_prefix"] + text[0].lower() + text[1:]  # que no parezca el principal
        out.append(ProofSuggestion(key=f"{item['role']}-{item.get('order', 0)}-{what}", text=text))
    bonuses = sum(1 for i in items if i.get("role") == "bonus")
    if bonuses:
        label = texts["bonuses_one"] if bonuses == 1 else texts["bonuses"]
        out.append(ProofSuggestion(key="package-bonuses", text=label.format(n=bonuses)))
        out.append(ProofSuggestion(key="package-size", text=texts["package"].format(n=bonuses + 1)))
    # Dos piezas pueden dar la misma frase: se ofrece una vez.
    seen: set[str] = set()
    return [s for s in out if not (s.text in seen or seen.add(s.text))]


def dismissed_path(user_id: Any, product_id: Any) -> str:
    return f"{user_id}/{product_id}/proofs/dismissed.json"


def parse_dismissed(data: bytes | None) -> set[str]:
    """Los textos descartados (se guardan por texto: si la cifra cambia, se vuelve a ofrecer)."""
    if not data:
        return set()
    try:
        value = json.loads(data)
    except ValueError:
        return set()
    return {t for t in value if isinstance(t, str)} if isinstance(value, list) else set()


def pending(
    suggestions: list[ProofSuggestion], approved: list[dict], dismissed: set[str]
) -> list[ProofSuggestion]:
    """Lo que aún falta decidir: ni aprobado (mismo texto ya en `ad_proofs`) ni descartado."""
    taken = {(p.get("text") or "").strip().casefold() for p in approved}
    taken |= {t.strip().casefold() for t in dismissed}
    return [s for s in suggestions if s.text.casefold() not in taken]

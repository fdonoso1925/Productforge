"""Descripción de un order bump para cargarlo como producto en Hotmart, SIN IA.

Hotmart pide una descripción de al menos 200 caracteres al registrar un producto («Descrição: crie
uma descrição detalhada para os compradores (mínimo de 200 caracteres)», Central de Ayuda). Cada
order bump se vende allí como un producto aparte, así que necesita la suya.

Se arma solo con lo que el paquete ya tiene (promesa, índice y texto de checkout de la pieza), en
el idioma del mercado: nada se inventa (ni cifras, ni testimonios, ni garantías) y no cuesta IA.
"""

from app.content.schemas import Format

MIN_CHARS = 200
MAX_CHARS = 2000
MAX_BULLETS = 7

FORMAT_NAMES: dict[str, dict[str, str]] = {
    "pt-BR": {
        Format.PDF_GUIDE: "guia em PDF",
        Format.EPUB: "e-book (EPUB)",
        Format.MIND_MAP: "mapa mental",
        Format.CONCEPT_MAP: "mapa conceitual",
        Format.SHEET: "planilha editável (Excel/Google Sheets)",
        Format.CHECKLIST: "checklist em PDF",
        Format.BLUEPRINT: "blueprint em PDF",
        Format.EDITABLE_TEMPLATE: "modelo editável (Word/PowerPoint)",
        Format.PLANNER: "planner em PDF",
        Format.SWIPE_FILE: "coletânea pronta em PDF",
        Format.PRINTABLE: "folhas para imprimir em PDF",
    },
    "es-LATAM": {
        Format.PDF_GUIDE: "guía en PDF",
        Format.EPUB: "e-book (EPUB)",
        Format.MIND_MAP: "mapa mental",
        Format.CONCEPT_MAP: "mapa conceptual",
        Format.SHEET: "planilla editable (Excel/Google Sheets)",
        Format.CHECKLIST: "checklist en PDF",
        Format.BLUEPRINT: "blueprint en PDF",
        Format.EDITABLE_TEMPLATE: "plantilla editable (Word/PowerPoint)",
        Format.PLANNER: "planner en PDF",
        Format.SWIPE_FILE: "colección lista para usar en PDF",
        Format.PRINTABLE: "hojas para imprimir en PDF",
    },
}

LABELS = {
    "pt-BR": {
        "includes": "O que você recebe:",
        "format": "Formato: {fmt}. Material digital, com acesso logo após a confirmação"
        " do pagamento.",
        "complement": "Complemento de «{main}».",
    },
    "es-LATAM": {
        "includes": "Qué recibes:",
        "format": "Formato: {fmt}. Material digital, con acceso apenas se confirma el pago.",
        "complement": "Complemento de «{main}».",
    },
}


def _sentence(text: str) -> str:
    text = " ".join((text or "").split())
    return text if not text or text[-1] in ".!?…" else f"{text}."


def _words(text: str) -> set[str]:
    return {
        w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if len(w) > 3
    }


def _repeats(a: str, b: str) -> bool:
    """Dos frases que dicen casi lo mismo (la promesa y el texto de checkout suelen hacerlo)."""
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.5


def bump_description(market: str, item: dict, checkout_text: str = "", main_title: str = "") -> str:
    """Texto plano para el campo «Descripción» de Hotmart (≥ 200 y ≤ 2000 caracteres)."""
    labels = LABELS.get(market, LABELS["es-LATAM"])
    names = FORMAT_NAMES.get(market, FORMAT_NAMES["es-LATAM"])
    fmt = names.get(item.get("format") or "", item.get("format") or "")
    intro = [_sentence(item.get("promise") or "")]
    checkout = _sentence(checkout_text)
    if checkout and not _repeats(checkout, intro[0]):
        intro.append(checkout)
    bullets = [" ".join(b.split()) for b in item.get("table_of_contents") or [] if b.strip()]
    closing = [labels["format"].format(fmt=fmt)]
    if main_title:
        closing.append(labels["complement"].format(main=" ".join(main_title.split())))

    def build(count: int) -> str:
        parts = [" ".join(p for p in intro if p)]
        if count:
            parts.append(labels["includes"] + "\n" + "\n".join(f"• {b}" for b in bullets[:count]))
        parts.append(" ".join(closing))
        return "\n\n".join(p for p in parts if p)

    count = min(len(bullets), MAX_BULLETS)
    text = build(count)
    while len(text) > MAX_CHARS and count > 0:
        count -= 1
        text = build(count)
    return text[:MAX_CHARS]

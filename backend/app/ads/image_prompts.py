"""Paquete de imágenes para crear por cuenta propia (sin IA, solo armado de texto).

Por cada borrador del lote: la búsqueda lista para Pixabay (con enlaces) y un prompt de calidad
para generarla en Gemini, ChatGPT o Midjourney, en el formato de cada anuncio y dejando calma la
zona donde irá el texto. La imagen que el usuario consiga se sube y se usa de fondo
(`PUT /ads/creatives/{id}/image`).

Lo que viaja aquí es del propio lote (escena y palabras que escribió la IA, nicho y producto del
usuario): no sale a ningún servicio, solo se muestra para copiar.
"""

from urllib.parse import quote

from app.ads import rules
from app.ads.marks import strip_marks
from app.ads.schemas import CreativeDraft
from app.templates_engine.model import Palette

SIZES = {"4x5": (1080, 1350), "9x16": (1080, 1920), "1x1": (1080, 1080)}
ORIENTATION = {"4x5": "vertical", "9x16": "vertical", "1x1": "horizontal"}

# Dónde cae el texto en cada formato (zona segura de `ad_templates/specs.json`).
TEXT_ZONE = {
    "4x5": "the upper two thirds",
    "9x16": "the area between 14% and 65% of the height (top and middle)",
    "1x1": "the upper and central area",
}


def pixabay_links(keywords: list[str], ratio: str) -> list[dict[str, str]]:
    orientation = ORIENTATION.get(ratio, "vertical")
    out = []
    for keyword in [k.strip() for k in keywords if k.strip()]:
        url = f"https://pixabay.com/images/search/{quote(keyword)}/?orientation={orientation}"
        out.append({"keyword": keyword, "url": url})
    return out


def generation_prompt(
    *, scene: str, ratio: str, niche: str, product: str, palette: Palette, sensitive: bool
) -> str:
    """Prompt en inglés (los generadores rinden mejor así); la escena va como la escribió la IA."""
    width, height = SIZES[ratio]
    people = (
        "No recognizable faces: show hands, objects, the place or the scenery instead. "
        if sensitive
        else "If people appear, they look natural and candid (not posed), diverse, "
        "Latin American, never looking at the camera with a fake smile. "
    )
    return (
        "Photorealistic editorial photograph, background for a social media ad "
        f"({ratio.replace('x', ':')}, {width}x{height} px).\n"
        f"Scene: {scene.strip()}\n"
        f"Context: it promotes a digital product about «{niche}» called «{product}»; the photo "
        "must clearly belong to that world.\n"
        f"Composition: headline text will be placed over {TEXT_ZONE[ratio]}, so keep that area "
        "calm and uncluttered (soft, out-of-focus background, few details); put the main "
        "subject toward the lower part and the edges. Leave natural negative space.\n"
        "Light and style: the light described in the scene (soft natural light if it says none), "
        "warm and inviting, shallow depth of field, "
        "high detail, realistic textures, shot on a full-frame camera with a 35mm lens, "
        "subtle film grain.\n"
        f"Color: harmonize with {palette.primary}, {palette.accent} and {palette.background} "
        "without tinting the whole photo.\n"
        f"{people}"
        "Do NOT include any text, letters, numbers, logos, watermarks, brand names, frames, "
        "screens with UI or collages. Avoid stock-photo clichés, oversaturated colors, plastic "
        "skin, distorted hands and extra fingers."
    )


def batch_image_prompts(
    creatives: list[dict], *, niche: str, product: str, palette: Palette
) -> list[dict]:
    """Un elemento por borrador (grupo de formatos), en el orden del lote."""
    groups: dict[str, list[dict]] = {}
    for creative in creatives:
        if creative.get("status") == "discarded":
            continue
        groups.setdefault(creative["group_id"], []).append(creative)
    sensitive = rules.is_sensitive(niche)
    out = []
    for number, (group_id, items) in enumerate(groups.items(), start=1):
        lead = items[0]
        draft = CreativeDraft.model_validate(lead["copy"])
        ratios = sorted({c["ratio"] for c in items}, key=list(SIZES).index)
        out.append(
            {
                "number": number,
                "group_id": group_id,
                "creative_ids": {c["ratio"]: c["id"] for c in items},
                "angle": lead["angle"],
                "headline": strip_marks(draft.image.headline),
                "scene": draft.scene,
                "keywords": list(draft.stock_keywords),
                "own_image": any(c.get("image_provider") == "own" for c in items),
                "pixabay": pixabay_links(list(draft.stock_keywords), ratios[0]),
                "prompts": {
                    ratio: generation_prompt(
                        scene=draft.scene,
                        ratio=ratio,
                        niche=niche,
                        product=product,
                        palette=palette,
                        sensitive=sensitive,
                    )  # fmt: skip
                    for ratio in ratios
                },
            }
        )
    return out


def as_text(items: list[dict], product: str) -> str:
    """Todo el paquete en un .txt para copiar o descargar."""
    lines = [f"Imágenes para los anuncios de «{product}»", ""]
    for item in items:
        lines += [
            f"=== Anuncio {item['number']}: {item['headline']}",
            f"Escena: {item['scene']}",
            "Pixabay: " + " | ".join(f"{p['keyword']} → {p['url']}" for p in item["pixabay"]),
        ]
        for ratio, prompt in item["prompts"].items():
            lines += ["", f"--- Prompt {ratio.replace('x', ':')} ---", prompt]
        lines.append("")
    return "\n".join(lines)

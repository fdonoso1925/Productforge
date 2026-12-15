"""Reglas de Redes sociales: lo que la IA escribe solo se acepta si cumple estas reglas y queda en
verde en el mismo semáforo de políticas que los anuncios (lo que no, vuelve a la IA como feedback).

Las imágenes y los reels reutilizan las reglas de los anuncios (largos, plantillas, cifras que no
están en el brief); acá se agregan las del texto de la publicación y las del carrusel."""

import re

from app.ads import rules as ad_rules
from app.ads.marks import strip_marks
from app.ads.schemas import AdBrief, AdCopy, AdProof, CreativeDraft, PolicyNote, PolicyVerdict
from app.social.schemas import CarouselPost, ImagePost, ReelPost, SocialText
from app.video import rules as video_rules

CAPTION_MAX = 2000  # Instagram admite 2200: margen para el enlace y los hashtags
CAPTION_MIN = 80
HASHTAGS = (5, 12)
HASHTAG = re.compile(r"^[^\W_][\w]{1,40}$", re.UNICODE)
SLIDES = (3, 7)
SLIDE_TITLE_WORDS = 8
SLIDE_BODY_WORDS = 22
# Plantillas de imagen para publicaciones orgánicas. Sin precio ni pruebas: la oferta con precio,
# los testimonios y las notificaciones son cosas de anuncio.
VALUE_TEMPLATES = (
    "headline_bold",
    "photo_headline",
    "question",
    "checklist",
    "how",
    "myth",
    "note",
)
SALE_TEMPLATES = (*VALUE_TEMPLATES, "product_mockup", "objection")
# Relleno solo para reutilizar `check_draft` (que también revisa el texto de Ads Manager, que una
# publicación no tiene): sus errores «ad.…» se descartan.
_NO_AD = AdCopy(primary_short="-", primary_long="-" * 300, headline="-", description="-")


def templates_for(purpose: str) -> tuple[str, ...]:
    return SALE_TEMPLATES if purpose == "sale" else VALUE_TEMPLATES


def hashtag(raw: str) -> str:
    return raw.strip().lstrip("#").replace(" ", "")


def text_errors(post: SocialText, brief: AdBrief) -> list[str]:
    e: list[str] = []
    caption = post.caption.strip()
    if not CAPTION_MIN <= len(caption) <= CAPTION_MAX:
        e.append(f"caption tiene {len(caption)} caracteres (entre {CAPTION_MIN} y {CAPTION_MAX}).")
    if "#" in caption:
        e.append("caption no lleva hashtags: van aparte, en hashtags.")
    if "http" in caption.lower() or "www." in caption.lower():
        e.append("caption no lleva enlaces: el sistema agrega el del usuario donde corresponde.")
    lo, hi = HASHTAGS
    tags = [hashtag(t) for t in post.hashtags]
    if not lo <= len(tags) <= hi:
        e.append(f"hashtags debe tener entre {lo} y {hi} ítems.")
    bad = [t for t in tags if not HASHTAG.match(t)]
    if bad:
        e.append(f"El hashtag «{bad[0]}» no es válido: una sola palabra, sin espacios ni signos.")
    if len(set(t.lower() for t in tags)) != len(tags):
        e.append("hashtags no puede repetir ítems.")
    allowed = video_rules.allowed_numbers(brief)
    invented = [
        n for n in video_rules.DIGITS.findall(caption) if n.replace(",", ".") not in allowed
    ]
    if invented:
        e.append(
            f"caption muestra la cifra «{invented[0]}», que no está en el brief: no inventes "
            "números, plazos, precios ni cantidades."
        )
    if not post.topic.strip():
        e.append("topic no puede estar vacío.")
    return e


def as_draft(post: ImagePost) -> CreativeDraft:
    return CreativeDraft(
        template_id=post.template_id,
        image=post.image,
        ad=_NO_AD,
        scene=post.scene,
        stock_keywords=post.stock_keywords,
    )


def image_errors(post: ImagePost, brief: AdBrief) -> list[str]:
    errors = text_errors(post, brief)
    errors += [
        e
        for e in ad_rules.check_draft(
            as_draft(post), allowed_templates=templates_for(post.purpose), brief=brief, proofs=[]
        )
        if not e.startswith("ad.")
    ]
    allowed = video_rules.allowed_numbers(brief)
    for text in image_texts(post):
        invented = [
            n for n in video_rules.DIGITS.findall(text) if n.replace(",", ".") not in allowed
        ]
        if invented:
            errors.append(f"La imagen muestra la cifra «{invented[0]}», que no está en el brief.")
            break
    if post.image.price_text.strip():
        errors.append("image.price_text va vacío: una publicación orgánica no muestra precio.")
    return errors


def image_texts(post: ImagePost) -> list[str]:
    img = post.image
    return [
        t
        for t in (
            strip_marks(img.headline),
            img.subheadline,
            img.kicker,
            img.cta_text,
            img.note,
            *img.bullets,
        )  # fmt: skip
        if t
    ]


def carousel_errors(post: CarouselPost, brief: AdBrief) -> list[str]:
    e = text_errors(post, brief)
    lo, hi = SLIDES
    if not lo <= len(post.slides) <= hi:
        e.append(f"slides debe tener entre {lo} y {hi} láminas.")
    allowed = video_rules.allowed_numbers(brief)
    for i, slide in enumerate(post.slides):
        if not slide.title.strip():
            e.append(f"slides[{i}].title no puede estar vacío.")
        if ad_rules.words(slide.title) > SLIDE_TITLE_WORDS:
            e.append(f"slides[{i}].title supera {SLIDE_TITLE_WORDS} palabras.")
        if ad_rules.words(slide.body) > SLIDE_BODY_WORDS:
            e.append(f"slides[{i}].body supera {SLIDE_BODY_WORDS} palabras.")
        for text in (slide.title, slide.body):
            if "*" in text:
                e.append(f"slides[{i}] no lleva asteriscos ni marcado.")
            invented = [
                n for n in video_rules.DIGITS.findall(text) if n.replace(",", ".") not in allowed
            ]
            # El número de paso («1.», «2.») es parte del diseño, no un dato: se permite hasta 9.
            invented = [n for n in invented if not (n.isdigit() and int(n) <= len(post.slides))]
            if invented:
                e.append(f"slides[{i}] muestra la cifra «{invented[0]}», que no está en el brief.")
    if not post.scene.strip() or not 2 <= len(post.stock_keywords) <= 3:
        e.append("scene es obligatorio y stock_keywords debe tener 2 o 3 palabras clave en inglés.")
    return e


def reel_errors(post: ReelPost, brief: AdBrief) -> list[str]:
    e = text_errors(post, brief) + video_rules.check_script(post.script, brief)
    if not post.scene.strip() or not 2 <= len(post.stock_keywords) <= 3:
        e.append("scene es obligatorio y stock_keywords debe tener 2 o 3 palabras clave en inglés.")
    return e


def visible_text(post: SocialText) -> str:
    parts = [post.caption]
    if isinstance(post, ImagePost):
        parts += image_texts(post)
    elif isinstance(post, CarouselPost):
        parts += [f"{s.title}\n{s.body}" for s in post.slides]
    elif isinstance(post, ReelPost):
        parts += [t for _, t in video_rules.script_texts(post.script) if t]
    return "\n".join(p for p in parts if p)


def policy(post: SocialText, brief: AdBrief, proofs: list[AdProof] | None = None) -> PolicyVerdict:
    """El mismo semáforo de políticas de Meta que los anuncios (con el texto de la publicación)."""
    notes: list[PolicyNote] = ad_rules.text_policy_notes(
        visible_text(post), brief, proofs or [], brief.market
    )
    return PolicyVerdict(status=ad_rules.worst_status(notes), notes=notes)  # type: ignore[arg-type]


CHECKS = {"image": image_errors, "carousel": carousel_errors, "reel": reel_errors}


def errors_for(kind: str, post: SocialText, brief: AdBrief) -> list[str]:
    """Errores duros + observaciones de políticas (todo vuelve a la IA como feedback)."""
    errors = CHECKS[kind](post, brief)  # type: ignore[operator]
    errors += [f"Política ({n.rule}): {n.text}" for n in policy(post, brief).notes]
    return errors

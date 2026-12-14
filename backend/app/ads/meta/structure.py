"""Estructura CBO 3-1-5: qué piezas del lote van a Meta y en qué campaña.

Una **pieza** es un mensaje distinto: un borrador de imagen (todos sus formatos juntos, `group_id`)
o un video. En CBO se crean hasta 3 campañas, cada una con 1 conjunto y hasta 5 anuncios distintos
(15 en total), mezclando ángulos y repartiendo los videos para que cada campaña lleve al menos uno
si los hay. El presupuesto diario que escribe el usuario es el TOTAL y se divide entre las campañas.

Todo es determinista (mismo lote → mismo reparto): el plan que ve el usuario antes de subir es el
mismo que ejecuta el job, y el job guarda el reparto en `ad_batches.meta.campaigns` para que
reintentar complete lo que falta sin mover anuncios de campaña.
"""

from dataclasses import dataclass, field

from app.ads.meta.client import ZERO_DECIMAL, MetaError, minor_units

STRUCTURE = "3x1x5"
CAMPAIGNS = 3
ADS_PER_CAMPAIGN = 5
TARGET = CAMPAIGNS * ADS_PER_CAMPAIGN
MAX_VIDEOS = (
    5  # de los 15, como mucho 5 videos: el resto, imágenes (si faltan imágenes, más videos)
)
FEED_RATIOS = ("4x5", "1x1")  # el primero que exista va al feed
VERTICAL_RATIO = "9x16"  # stories y reels


@dataclass
class Piece:
    key: str  # «g:<group_id>» o «v:<video_id>»
    kind: str  # image | video
    angle: str
    rows: list[dict] = field(default_factory=list)  # creativos (formatos) o el video
    score: int = 0
    order: str = ""  # desempate estable (fecha de creación + id)

    @property
    def primary(self) -> dict:
        """La fila que «es» el anuncio: guarda creative_id/ad_id y da el nombre. En imágenes, el
        formato del feed (4:5, si no 1:1, si no el vertical)."""
        if self.kind == "video":
            return self.rows[0]
        by_ratio = {r.get("ratio"): r for r in self.rows}
        for ratio in (*FEED_RATIOS, VERTICAL_RATIO):
            if ratio in by_ratio:
                return by_ratio[ratio]
        return self.rows[0]

    @property
    def feed(self) -> dict | None:
        by_ratio = {r.get("ratio"): r for r in self.rows}
        return next((by_ratio[r] for r in FEED_RATIOS if r in by_ratio), None)

    @property
    def vertical(self) -> dict | None:
        return next((r for r in self.rows if r.get("ratio") == VERTICAL_RATIO), None)

    @property
    def ratios(self) -> list[str]:
        return sorted({r.get("ratio") or "" for r in self.rows})

    @property
    def uploaded(self) -> bool:
        return any((r.get("meta") or {}).get("ad_id") for r in self.rows)


def image_pieces(creatives: list[dict]) -> list[Piece]:
    """Agrupa los formatos de cada borrador (solo las filas que se pueden subir)."""
    groups: dict[str, Piece] = {}
    for c in creatives:
        key = f"g:{c.get('group_id') or c['id']}"
        piece = groups.get(key)
        if piece is None:
            piece = groups[key] = Piece(
                key=key,
                kind="image",
                angle=c.get("angle") or "general",
                score=int(c.get("pre_score") or 0),
                order=f"{c.get('created_at') or ''}|{key}",
            )
        piece.rows.append(c)
    for piece in groups.values():
        piece.rows.sort(key=lambda r: r.get("ratio") or "")
    return list(groups.values())


def video_pieces(videos: list[dict]) -> list[Piece]:
    return [
        Piece(
            key=f"v:{v['id']}",
            kind="video",
            angle=v.get("angle") or "general",
            rows=[v],
            order=f"{v.get('created_at') or ''}|{v['id']}",
        )
        for v in videos
    ]


def by_angle_round_robin(pieces: list[Piece]) -> list[Piece]:
    """Intercala ángulos (dolor, mecanismo, oferta, dolor, mecanismo…): elegir los primeros N
    cubre la mayor cantidad de ángulos distintos. En cada ángulo, primero el mejor pre-score."""
    buckets: dict[str, list[Piece]] = {}
    for p in sorted(pieces, key=lambda p: (-p.score, p.order)):
        buckets.setdefault(p.angle, []).append(p)
    out: list[Piece] = []
    queues = [buckets[a] for a in sorted(buckets)]
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def choose(pieces: list[Piece]) -> list[Piece]:
    """Las (hasta) 15 piezas que se suben: hasta 5 videos y el resto imágenes, ángulos variados."""
    videos = by_angle_round_robin([p for p in pieces if p.kind == "video"])
    images = by_angle_round_robin([p for p in pieces if p.kind == "image"])
    chosen_videos = videos[:MAX_VIDEOS]
    chosen_images = images[: TARGET - len(chosen_videos)]
    room = TARGET - len(chosen_videos) - len(chosen_images)
    chosen_videos += videos[MAX_VIDEOS : MAX_VIDEOS + room]  # faltan imágenes: más videos
    return chosen_videos + chosen_images


def assign(pieces: list[Piece]) -> list[list[str]]:
    """Reparte las piezas elegidas en hasta 3 campañas parejas: primero los videos (uno por
    campaña en ronda) y después las imágenes en la campaña con menos anuncios, prefiriendo una que
    todavía no tenga ese ángulo. Devuelve las claves por campaña (sin campañas vacías)."""
    chosen = choose(pieces)
    if not chosen:
        return []
    count = min(CAMPAIGNS, len(chosen))
    campaigns: list[list[Piece]] = [[] for _ in range(count)]
    videos = [p for p in chosen if p.kind == "video"]
    for i, p in enumerate(videos):
        campaigns[i % count].append(p)
    for p in (p for p in chosen if p.kind == "image"):
        best = min(
            (i for i in range(count) if len(campaigns[i]) < ADS_PER_CAMPAIGN),
            key=lambda i: (len(campaigns[i]), any(x.angle == p.angle for x in campaigns[i]), i),
        )
        campaigns[best].append(p)
    return [[p.key for p in c] for c in campaigns if c]


def split_budget(total: float, count: int, currency: str) -> list[float]:
    """Distribuye unidades enteras para conservar el presupuesto exacto."""
    scale = 1 if currency.upper() in ZERO_DECIMAL else 100
    units = minor_units(total, currency)
    if units / scale != total or units < count:
        raise MetaError("Presupuesto insuficiente o con demasiados decimales para la moneda.")
    share, remainder = divmod(units, count)
    return [(share + (i < remainder)) / scale for i in range(count)]

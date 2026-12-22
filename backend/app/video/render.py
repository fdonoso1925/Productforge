"""Del guion al MP4: escenas → cuadros por tubería a ffmpeg + audio sintetizado, en un paso.

ffmpeg viene en el paquete `imageio-ffmpeg` (versión fijada): no hay que instalar nada en el
sistema ni en la imagen Docker. Es CPU pura (~15–30 s por video): se llama desde un hilo.
"""

import io
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
from PIL import Image

from app.brand import Brand, video_mark, video_mark_size
from app.generators.bump_preview import inside_mockup
from app.generators.mockups import Spine, cached_mockup
from app.templates_engine.model import Template
from app.video.audio import wav_bytes
from app.video.engine import (
    DURATION,
    FPS,
    SAFE,
    SIZES,
    background,
    build_scenes,
    choose_look,
    frame_at,
    render_frames,
    timeline,
)
from app.video.schemas import VideoRatio, VideoScript
from app.video.style import fonts_from, palette_from

THUMB_AT = 2.6  # el gancho ya completo: buena miniatura
SAFE_SIDES = 0.06  # margen lateral de Meta (Reels/Stories) para la marca
MARK_GAP = 24  # aire entre la marca y el contenido de la escena


def ratio_of(lay) -> VideoRatio:
    return next(r for r, size in SIZES.items() if size == (lay.W, lay.H))


class VideoRenderError(RuntimeError):
    """ffmpeg no pudo codificar el video."""


@dataclass(frozen=True)
class VideoResult:
    mp4: bytes
    thumbnail: bytes  # PNG del gancho completo (miniatura del anuncio de video en Meta)
    duration: float
    width: int
    height: int


def _trim(image: Image.Image, pad: int = 24) -> Image.Image:
    box = image.getchannel("A").point(lambda a: 255 if a > 12 else 0).getbbox()
    if not box:
        return image
    x0, y0, x1, y1 = box
    return image.crop(
        (
            max(0, x0 - pad),
            max(0, y0 - pad),
            min(image.width, x1 + pad),
            min(image.height, y1 + pad),
        )
    )


def _scenes(
    script: VideoScript,
    product_name: str,
    template: Template,
    templates_dir: Path,
    ratio: VideoRatio,
    cover_png: bytes | None,
    spine: Spine | None = None,
    pages: Image.Image | None = None,
    photo: Image.Image | None = None,
    sheets: list[Image.Image] | None = None,
    seed: str = "video",
    reserve_top: int = 0,
):
    pal = palette_from(template, photo=photo is not None)
    fonts = fonts_from(template, templates_dir)
    book = bundle = None
    if cover_png:
        book = Image.open(io.BytesIO(cached_mockup("book", cover_png, spine))).convert("RGBA")
        bundle = Image.open(io.BytesIO(cached_mockup("bundle", cover_png, spine))).convert("RGBA")
        if pages is not None:
            # El cierre muestra el producto con su interior: el libro delante de sus páginas reales.
            inside = inside_mockup(pages, cached_mockup("book", cover_png, spine))
            bundle = Image.open(io.BytesIO(inside)).convert("RGBA")
    # Los mockups traen mucho margen transparente (para la sombra): se recortan a lo que se ve,
    # así el producto ocupa de verdad el espacio que le deja la escena.
    book = _trim(book) if book is not None else None
    bundle = _trim(bundle) if bundle is not None else None
    lay, scenes = build_scenes(
        script,
        product_name=product_name,
        pal=pal,
        fonts=fonts,
        ratio=ratio,
        mockup_book=book,
        mockup_bundle=bundle,
        photo=photo,
        sheets=sheets,
        look=choose_look(seed),
        reserve_top=reserve_top,
    )
    return pal, lay, scenes


def preview_frames(
    script: VideoScript,
    *,
    product_name: str,
    template: Template,
    templates_dir: Path,
    ratio: VideoRatio = "9x16",
    cover_png: bytes | None = None,
    seed: str = "preview",
    spine: Spine | None = None,
    pages: Image.Image | None = None,
    photo: Image.Image | None = None,
    sheets: list[Image.Image] | None = None,
) -> list[Image.Image]:
    """Un cuadro por escena con todo ya en pantalla (t = dur − 0,4): para revisar a ojo que no
    haya textos cortados, glifos faltantes ni sombras recortadas antes del render completo."""
    pal, lay, scenes = _scenes(
        script, product_name, template, templates_dir, ratio, cover_png, spine, pages, photo,
        sheets, seed,
    )  # fmt: skip
    base, shapes = background(lay, pal, seed)
    out, offset = [], 0.0
    for scene in scenes:
        t = scene.dur - 0.4
        out.append(frame_at(lay, scene, t, base, shapes, offset + t).convert("RGB"))
        offset += scene.dur
    return out


def brand_mark(lay, scenes, pal, seed: str, brand: Brand | None):
    """El logo y nombre del usuario (Ajustes → Tu marca), como en las imágenes: una esquina fija
    dentro de la zona segura de Meta, la más tranquila de un cuadro de cada escena."""
    if brand is None or not brand.active():
        return None
    base, shapes = background(lay, pal, seed)
    samples, offset = [], 0.0
    for scene in scenes:
        t = scene.dur - 0.4
        samples.append(frame_at(lay, scene, t, base, shapes, offset + t).convert("RGB"))
        offset += scene.dur
    top = SAFE[ratio_of(lay)][0]  # la zona segura de Meta, no el inicio del contenido
    safe = (SAFE_SIDES, top, SAFE_SIDES, (lay.H - lay.bottom) / lay.H)
    return video_mark(samples, brand, safe=safe, top_only=True)


def render_video(
    script: VideoScript,
    *,
    product_name: str,
    template: Template,
    templates_dir: Path,
    ratio: VideoRatio = "9x16",
    cover_png: bytes | None = None,
    seed: str = "video",
    spine: Spine | None = None,
    pages: Image.Image | None = None,
    photo: Image.Image | None = None,
    sheets: list[Image.Image] | None = None,
    brand: Brand | None = None,
) -> VideoResult:
    reserve = 0
    if brand is not None and brand.active():
        mark_h, margin = video_mark_size(*SIZES[ratio])
        reserve = margin + mark_h + MARK_GAP  # franja propia de la marca: nada la tapa
    pal, lay, scenes = _scenes(
        script, product_name, template, templates_dir, ratio, cover_png, spine, pages, photo,
        sheets, seed, reserve,
    )  # fmt: skip
    events = timeline(scenes)
    mark = brand_mark(lay, scenes, pal, seed, brand)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    thumb: Image.Image | None = None
    with tempfile.TemporaryDirectory(prefix="pf-video-") as tmp:
        wav = Path(tmp) / "audio.wav"
        wav.write_bytes(wav_bytes(DURATION, events))
        partial, final = Path(tmp) / "video.part.mp4", Path(tmp) / "video.mp4"
        cmd = [
            ffmpeg, "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{lay.W}x{lay.H}", "-r", str(FPS),
            "-i", "-", "-i", str(wav),
            "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            "-f", "mp4", str(partial),
        ]  # fmt: skip
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: S603
        assert proc.stdin is not None
        thumb_index = round(THUMB_AT * FPS)
        try:
            for index, frame in enumerate(render_frames(lay, scenes, pal, seed)):
                rgb = frame.convert("RGB")
                if mark is not None:
                    rgb.paste(mark[0], mark[1], mark[0])
                if index == thumb_index:
                    thumb = rgb
                proc.stdin.write(rgb.tobytes())
        except BrokenPipeError:
            pass  # ffmpeg terminó antes: su error se reporta abajo
        finally:
            proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait() != 0 or not partial.exists():
            raise VideoRenderError(f"ffmpeg no pudo codificar el video: {stderr[-400:]}")
        os.replace(partial, final)
        mp4 = final.read_bytes()
    buffer = io.BytesIO()
    (thumb or Image.new("RGB", (lay.W, lay.H), pal.bg)).save(buffer, "PNG", optimize=True)
    return VideoResult(
        mp4=mp4, thumbnail=buffer.getvalue(), duration=DURATION, width=lay.W, height=lay.H
    )


def probe_seconds(mp4: bytes) -> tuple[int, float]:
    """Cuadros y segundos reales del MP4 (para verificar el render sin ffprobe)."""
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as handle:
        handle.write(mp4)
        path = handle.name
    try:
        return imageio_ffmpeg.count_frames_and_secs(path)
    finally:
        os.unlink(path)

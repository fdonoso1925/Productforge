"""Lo que escribe la IA para Redes sociales. Todos los campos son obligatorios (los que pueden ir
vacíos se piden como "" o lista vacía): un schema con muchos opcionales es «demasiado complejo» para
la salida estructurada."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ads.schemas import ImageCopy
from app.video.schemas import VideoScript

PostKind = Literal["image", "carousel", "reel"]
Purpose = Literal["value", "sale"]
Network = Literal["instagram", "facebook"]
NETWORKS: tuple[Network, ...] = ("instagram", "facebook")


class SocialText(BaseModel):
    """Texto de la publicación (el que va debajo de la imagen o del reel)."""

    model_config = ConfigDict(extra="forbid")

    topic: str = Field(description="De qué trata, en 3 a 8 palabras (para el usuario)")
    purpose: Purpose = Field(description="value = educa o entretiene; sale = presenta el producto")
    caption: str = Field(description="Texto de la publicación, sin hashtags")
    hashtags: list[str] = Field(description="5 a 12 hashtags del nicho, sin el símbolo #")


class ImagePost(SocialText):
    template_id: str = Field(description="Plantilla de la imagen, una de allowed_templates")
    image: ImageCopy
    scene: str = Field(description="Foto de fondo en una frase")
    stock_keywords: list[str] = Field(description="2 o 3 búsquedas de stock en inglés")


class ImagePosts(BaseModel):
    posts: list[ImagePost]


class Slide(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="Titular de la lámina (máximo 8 palabras)")
    body: str = Field(description="Desarrollo breve (máximo 22 palabras); vacío en la portada")


class CarouselPost(SocialText):
    slides: list[Slide] = Field(description="3 a 7 láminas: portada, desarrollo y cierre")
    scene: str = Field(description="Foto de fondo de la portada en una frase")
    stock_keywords: list[str] = Field(description="2 o 3 búsquedas de stock en inglés")


class CarouselPosts(BaseModel):
    posts: list[CarouselPost]


class ReelPost(SocialText):
    script: VideoScript
    scene: str = Field(description="Foto de fondo del gancho y del cierre en una frase")
    stock_keywords: list[str] = Field(description="2 o 3 búsquedas de stock en inglés")


SCHEMAS: dict[str, type[BaseModel]] = {
    "image": ImagePost,
    "carousel": CarouselPost,
    "reel": ReelPost,
}

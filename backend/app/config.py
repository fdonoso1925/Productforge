from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Configuración desde variables de entorno (ver .env.example en la raíz)."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # "production" activa las validaciones de arranque y apaga /docs y /openapi.json.
    environment: str = "development"

    # Freno ante loops en los endpoints con IA (no es una cuota de costo; ver app/security.py).
    rate_limit_per_minute: int = 30
    rate_limit_per_hour: int = 300
    max_body_bytes: int = 1_000_000

    supabase_url: str = "http://127.0.0.1:54321"
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    supabase_jwt_issuer: str = ""  # Solo para emisores personalizados.

    allowed_emails: Annotated[list[str], NoDecode] = Field(default_factory=list)
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    anthropic_api_key: str = ""
    claude_model_outline: str = "claude-opus-5-5"
    claude_model_content: str = "claude-opus-5-5"
    # Order bumps y bonus: Sonnet (~2,5x más barato). El principal sigue con Opus.
    claude_model_secondary: str = "claude-sonnet-5-5"
    claude_effort: str = "high"

    prompts_dir: Path = BACKEND_DIR.parent / "prompts"
    templates_dir: Path = BACKEND_DIR.parent / "templates"
    ad_templates_dir: Path = BACKEND_DIR.parent / "ad_templates"

    # true: el worker de jobs corre dentro de la API (desarrollo). En producción, proceso aparte.
    worker_inline: bool = False

    # URL pública del frontend: a dónde vuelve el navegador tras autorizar Google Drive.
    frontend_url: str = "http://localhost:3000"

    # Google Drive (OAuth de Google). Credenciales de un cliente "Aplicación web" en Cloud Console.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/storage/drive/callback"
    # Clave Fernet que cifra los tokens OAuth en la base.
    token_encryption_key: str = ""

    # Creativos para Meta Ads: proveedores de imagen (claves solo en el backend).
    # El orden manda; sin clave un proveedor queda fuera. Gemini no tiene cuota gratis para
    # imágenes: solo se usa si `gemini_daily_usd_cap` > 0 (tope diario en USD, 0 = apagado).
    image_providers: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["pixabay"])
    gemini_api_key: str = ""
    pixabay_api_key: str = ""
    gemini_image_model: str = "gemini-3.1-flash-lite-image"
    gemini_image_price_usd: float = 0.034
    gemini_daily_usd_cap: float = 0.0
    # Revisión visual con IA de cada anuncio compuesto (la IA mira el PNG; ~2 centavos por imagen).
    ad_visual_review: bool = True
    # Revisión del editor jefe de cada pieza del paquete (la IA mira el PDF) y una reescritura si
    # la nota es menor que 7. Más IA (y tiempo) por pieza: calidad primero.
    package_quality_review: bool = True

    # Videos con el motor de Lemo-Opuscar (opcional): carpeta de la librería ya instalada
    # (`setup.sh deps`: Node 20+, playwright-core y Chromium sin ventana) y ffmpeg 7+. Vacío o
    # incompleto = la opción no aparece y se usa el motor propio de motion graphics.
    lemo_opuscar_home: str = ""
    lemo_ffmpeg: str = ""  # ruta de ffmpeg 7+; vacío = el del PATH
    lemo_node: str = "node"

    # Meta Marketing API (subir anuncios en PAUSA y leer métricas). Token de un usuario del sistema
    # con `ads_management`; solo en el backend. Sin token o sin cuenta publicitaria queda apagado.
    meta_access_token: str = ""
    meta_ad_account_id: str = ""  # con o sin el prefijo «act_»
    meta_page_id: str = ""
    meta_instagram_user_id: str = ""  # opcional
    meta_pixel_id: str = ""  # opcional; con él se puede elegir el objetivo «ventas»
    meta_api_version: str = "v25.0"

    # Hotmart (solo lectura de ventas). Credenciales de Hotmart → Herramientas → Credenciales de
    # desarrollador. `hotmart_basic` es el valor «Basic …» que muestra Hotmart; si falta, se arma
    # con el ID y el secreto.
    hotmart_client_id: str = ""
    hotmart_client_secret: str = ""
    hotmart_basic: str = ""

    @field_validator("allowed_emails", "cors_origins", "image_providers", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("allowed_emails")
    @classmethod
    def _lower(cls, value: list[str]) -> list[str]:
        return [email.lower() for email in value]

    @property
    def jwt_issuer(self) -> str:
        return self.supabase_jwt_issuer.strip() or f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()

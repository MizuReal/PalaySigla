from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_OCR_TEMPLATES_SUBDIR = Path("OCR", "ocr_templates")


class Settings(BaseSettings):
    # populate_by_name keeps field-name kwargs working (tests) alongside the aliases
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    app_name: str = "PalaySigla"
    app_version: str = "0.1.0"
    contact_email: str = "dev@palaysigla.ph"
    cors_origins: str = "http://localhost:5173"

    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    geocode_min_interval_seconds: float = 1.0
    geocode_cache_ttl_seconds: int = 86400
    geocode_request_timeout_seconds: float = Field(default=5.0, ge=1.0)

    ip_rate_limit_max_requests: int = 10
    ip_rate_limit_window_seconds: int = 10

    # Supabase: server-side JWT validation (auth dependency).
    # SUPABASE_SECRET_KEY is accepted as an alias for SUPABASE_SERVICE_ROLE_KEY so a
    # misnamed deployment resolves instead of failing with 503 at request time.
    supabase_url: str = ""
    supabase_service_role_key: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SECRET_KEY"),
    )

    # Palay Assistant: Groq-hosted openai/gpt-oss-20b
    groq_chatbot_api_key: str = ""
    groq_chatbot_base_url: str = "https://api.groq.com/openai/v1"
    groq_chatbot_model: str = "openai/gpt-oss-20b"
    chat_max_tokens: int = Field(default=512, ge=64, le=4096)
    chat_request_timeout_seconds: float = Field(default=20.0, ge=1.0)
    chat_history_max_messages: int = Field(default=20, ge=1, le=40)

    # Per-IP chat rate limit: LLM calls are metered, so it stays stricter than geocode
    chat_rate_limit_max_requests: int = 6
    chat_rate_limit_window_seconds: int = 60

    # Scan OCR: sheet spec + handwritten-digit classifier. The model path must
    # point at a trained scan_digit.onnx; boot fails fast when it is missing.
    ocr_templates_dir: str = ""
    scan_digit_model_path: str = ""
    scan_digit_model_sha256: str = ""
    scan_digit_confidence_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    scan_ratio_mismatch_tolerance: float = Field(default=0.05, ge=0.0)
    scan_max_image_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    scan_inference_max_workers: int = Field(default=2, ge=1, le=8)
    scan_rate_limit_max_requests: int = 10
    scan_rate_limit_window_seconds: int = 60

    # Assessment detector: a YOLO11-S ONNX artifact trained at ASSESS_IMGSZ.
    # The boot validates the hash and the input shape, so a mismatched or
    # missing artifact fails fast instead of degrading every request.
    assess_model_path: str = ""
    assess_model_sha256: str = ""
    assess_imgsz: int = Field(default=1280, ge=320, le=1920)
    assess_confidence_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    assess_review_confidence_threshold: float = Field(default=0.55, ge=0.0, le=1.0)
    assess_iou_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    assess_max_image_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    assess_inference_max_workers: int = Field(default=1, ge=1, le=4)
    assess_rate_limit_max_requests: int = 10
    assess_rate_limit_window_seconds: int = 60

    # Assessment advice uses the same metered Groq key as the chat assistant,
    # so it gets its own strict per-IP window.
    assess_advice_rate_limit_max_requests: int = 6
    assess_advice_rate_limit_window_seconds: int = 60

    # Variety detector: an eight-class YOLO11 ONNX artifact, tiled at VARIETY_IMGSZ.
    # Optional by design: an empty path disables the output instead of failing the
    # boot, so the defect path keeps serving until the artifact is deployed.
    variety_model_path: str = ""
    variety_model_sha256: str = ""
    variety_imgsz: int = Field(default=1024, ge=320, le=1920)
    variety_confidence_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    variety_iou_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    variety_tile_overlap: float = Field(default=0.15, ge=0.0, le=0.5)
    variety_inference_max_workers: int = Field(default=1, ge=1, le=4)

    # Sensor fusion: optional sample-level multimodal head. An empty path keeps
    # the endpoint disabled; the image pipelines continue to serve.
    sensor_fusion_model_path: str = ""
    sensor_fusion_model_sha256: str = ""
    sensor_fusion_feature_spec_path: str = ""
    sensor_fusion_review_threshold: float = Field(default=0.55, ge=0.0, le=1.0)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def ocr_templates_path(self) -> Path:
        if self.ocr_templates_dir:
            return Path(self.ocr_templates_dir)
        # backend/app/core/config.py -> repo root
        return Path(__file__).resolve().parents[3] / DEFAULT_OCR_TEMPLATES_SUBDIR

    @property
    def nominatim_user_agent(self) -> str:
        # Nominatim requires a descriptive User-Agent per their usage policy
        return f"{self.app_name}/{self.app_version} ({self.contact_email})"


@lru_cache
def get_settings() -> Settings:
    return Settings()

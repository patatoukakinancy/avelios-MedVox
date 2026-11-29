"""Settings from backend/.env (python-dotenv). Values are never printed or logged."""
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_PATH = BACKEND_DIR / ".env"
DEFAULT_LATENCY_LOG = BACKEND_DIR / "logs" / "latency.jsonl"

log = logging.getLogger("medvox.config")


@dataclass(frozen=True)
class Settings:
    openai_api_key: str = field(default="", repr=False)
    realtime_model: str = ""
    transcribe_model: str = ""
    transcribe_language: str | None = "en"  # ISO-639-1; None omits the field
    max_session_seconds: float = 720
    idle_timeout_seconds: float = 90
    max_output_tokens: int = 500
    vad_threshold: float = 0.5
    vad_silence_ms: int = 500
    vad_prefix_padding_ms: int = 300
    # Lowest documented effort; "none" omits the field for models without reasoning.
    reasoning_effort: str | None = "minimal"
    latency_log_path: Path = DEFAULT_LATENCY_LOG
    # Actor + director: appraise tool, follow-up reply with a delivery directive.
    director_enabled: bool = True
    director_mode: str = "rules"  # only "rules" exists; anything else falls back to rules
    tool_timeout_ms: int = 2500   # tool response.created -> done; then cancel and answer without directive
    max_tool_rounds: int = 2      # tool responses that get a follow-up, per student turn
    max_appraise_per_session: int = 10
    # Selective disclosure by tool gating: locked facts only through reveal_fact (independent of the director).
    reveal_tool_enabled: bool = True
    max_reveals_per_session: int = 20
    # Voice: a reveal_fact call that arrives before the student's transcript waits this long for it (then fails closed).
    transcript_wait_ms: int = 800
    # Server-side mood (app/mood.py): append-only system notes; MOOD_SPEED adds voice output speed (voice only).
    mood_enabled: bool = True
    mood_speed_enabled: bool = True
    debug_events: bool = False  # debug.hello / debug.reveal to the client (fact ids!): behavior_check only, never demo
    epilogue_enabled: bool = True  # the voicemail after the consultation (needs the reveal tool)
    # POST /evaluate (Responses API). Empty eval_model -> evaluation_failed.
    eval_model: str = ""
    eval_timeout_seconds: float = 20  # frontend waits 30 s; clamped to [1, 25]
    eval_reasoning_effort: str | None = "low"
    eval_max_output_tokens: int = 2000  # includes reasoning tokens
    # POST /generate-case (Responses API, teacher tool). GENERATE_MODEL, else EVAL_MODEL; neither -> generation_failed.
    generate_model: str = ""
    generate_timeout_seconds: float = 90
    generate_reasoning_effort: str | None = "low"
    generate_max_output_tokens: int = 8000  # a full case is ~2-3k tokens; includes reasoning tokens
    # GET /cases/{patient_id}: hidden clinical facts for the teacher's patient file. There is no login, so while
    # this is on, anyone who can reach the server can read them. Off by default.
    teacher_view_enabled: bool = False

    @property
    def upstream_configured(self) -> bool:
        return bool(self.openai_api_key and self.realtime_model)


def load_env() -> None:
    load_dotenv(ENV_PATH, override=False)


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _num(name: str, default, cast):
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return cast(raw)
    except ValueError:
        log.warning("invalid number in %s, using default", name)  # name only, never the value
        return default


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    log.warning("invalid boolean in %s, using default", name)
    return default


def _director_mode() -> str:
    mode = _str("DIRECTOR_MODE", "rules").lower()
    if mode != "rules":
        log.warning("DIRECTOR_MODE %r not supported, using rules", mode)
    return "rules"


DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
)


def parse_cors_origins(raw: str | None) -> list[str]:
    """Comma-separated origins; empty/unset -> defaults. A wildcard is never allowed."""
    items = [o.strip().rstrip("/") for o in (raw or "").split(",")]
    items = [o for o in items if o]
    if "*" in items:
        log.warning("CORS_ORIGINS wildcard ignored")
        items = [o for o in items if o != "*"]
    return items or list(DEFAULT_CORS_ORIGINS)


def get_cors_origins() -> list[str]:
    load_env()
    return parse_cors_origins(os.getenv("CORS_ORIGINS"))


def get_settings() -> Settings:
    load_env()
    effort = _str("REASONING_EFFORT", "minimal")
    eval_effort = _str("EVAL_REASONING_EFFORT", "low")
    gen_effort = _str("GENERATE_REASONING_EFFORT", "low")
    lang = _str("TRANSCRIBE_LANGUAGE", "en")
    return Settings(
        openai_api_key=_str("OPENAI_API_KEY"),
        realtime_model=_str("REALTIME_MODEL"),
        transcribe_model=_str("TRANSCRIBE_MODEL"),
        transcribe_language=None if lang.lower() == "none" else lang,
        max_session_seconds=_num("MAX_SESSION_SECONDS", 720, float),
        idle_timeout_seconds=_num("IDLE_TIMEOUT_SECONDS", 90, float),
        max_output_tokens=_num("MAX_OUTPUT_TOKENS", 500, int),
        vad_threshold=_num("VAD_THRESHOLD", 0.5, float),
        vad_silence_ms=_num("VAD_SILENCE_MS", 500, int),
        vad_prefix_padding_ms=_num("VAD_PREFIX_PADDING_MS", 300, int),
        reasoning_effort=None if effort.lower() == "none" else effort,
        latency_log_path=Path(_str("LATENCY_LOG_PATH")) if _str("LATENCY_LOG_PATH") else DEFAULT_LATENCY_LOG,
        director_enabled=_bool("DIRECTOR_ENABLED", True),
        director_mode=_director_mode(),
        tool_timeout_ms=max(100, _num("TOOL_TIMEOUT_MS", 2500, int)),
        max_tool_rounds=max(1, _num("MAX_TOOL_ROUNDS", 2, int)),  # 0 would leave tool turns unanswered
        max_appraise_per_session=max(0, _num("MAX_APPRAISE_PER_SESSION", 10, int)),
        reveal_tool_enabled=_bool("REVEAL_TOOL_ENABLED", True),
        max_reveals_per_session=max(0, _num("MAX_REVEALS_PER_SESSION", 20, int)),
        transcript_wait_ms=max(0, _num("TRANSCRIPT_WAIT_MS", 800, int)),
        mood_enabled=_bool("MOOD_ENABLED", True),
        mood_speed_enabled=_bool("MOOD_SPEED", True),
        debug_events=_bool("DEBUG_EVENTS", False),
        epilogue_enabled=_bool("EPILOGUE_ENABLED", True),
        teacher_view_enabled=_bool("TEACHER_VIEW", False),
        eval_model=_str("EVAL_MODEL"),
        eval_timeout_seconds=min(25.0, max(1.0, _num("EVAL_TIMEOUT_SECONDS", 20, float))),
        eval_reasoning_effort=None if eval_effort.lower() == "none" else eval_effort,
        eval_max_output_tokens=max(16, _num("EVAL_MAX_OUTPUT_TOKENS", 2000, int)),
        generate_model=_str("GENERATE_MODEL") or _str("EVAL_MODEL"),  # same model as /evaluate unless set
        generate_timeout_seconds=min(180.0, max(5.0, _num("GENERATE_TIMEOUT_SECONDS", 90, float))),
        generate_reasoning_effort=None if gen_effort.lower() == "none" else gen_effort,
        generate_max_output_tokens=max(1500, _num("GENERATE_MAX_OUTPUT_TOKENS", 8000, int)),
    )

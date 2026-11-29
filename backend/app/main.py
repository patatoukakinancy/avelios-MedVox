import asyncio
import logging
import time

from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from . import case_generator as gen_mod
from . import epilogue as epilogue_mod
from . import eval_adapter
from . import gen_adapter
from . import evaluate as eval_mod
from . import session as session_mod
from .cases import (CaseLimitReached, CaseNotFound, CaseProtected, InvalidPatientId, delete_case, list_patients,
                    load_case, save_case)
from .config import get_cors_origins, get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("medvox.evaluate")

# Broken rubric.json or epilogues.json stops the server at import, before the first request.
eval_mod.get_rubric()
epilogue_mod.get_epilogues()

app = FastAPI(title="Standardized Patient Voice Simulator")

# CORS for the REST routes only (CORSMiddleware ignores WebSocket scopes). Explicit origins, never "*".
CORS_ORIGINS = get_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    allow_credentials=False,
)

# Injection points for tests (fake upstream, test settings). No network in tests.
settings_provider = get_settings
upstream_connect = session_mod.default_connect
evaluate_call = eval_adapter.call  # async (settings, instructions, content, schema) -> (raw dict, usage)
generate_call = gen_adapter.call  # async (settings, instructions, content) -> (raw dict, usage)


@app.get("/patients")
def get_patients() -> list[dict]:
    """[{patient_id, public_card, deletable}] only. Hidden clinical data never leaves the backend."""
    return list_patients()


def _http_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


@app.post("/evaluate")
async def post_evaluate(request: Request) -> JSONResponse:
    """Body parsed by hand so a bad request is always 400 {error}, never FastAPI's 422 {detail}."""
    started = time.monotonic()
    try:
        body = await request.json()
    except Exception:
        return _http_error(400, "bad_request", "body must be JSON")
    try:
        req = eval_mod.EvalRequest.model_validate(body)
    except ValidationError:
        return _http_error(400, "bad_request",
                           f"expected patient_id and 1-{eval_mod.MAX_LINES} transcript lines "
                           f"(role user|patient, non-empty text up to {eval_mod.MAX_CHARS} characters)")
    try:
        case = load_case(req.patient_id)  # only its rubric_extra (question labels, no facts) is used here
    except InvalidPatientId:
        return _http_error(400, "bad_request", "invalid patient_id")
    except (CaseNotFound, ValueError):
        return _http_error(404, "not_found", "unknown patient_id")

    lines = req.transcript
    n_user = sum(1 for l in lines if l.role == "user")
    settings = settings_provider()
    if not settings.eval_model or not settings.openai_api_key:
        log.warning("evaluate lines=%d status=502 reason=not configured", len(lines))
        return _http_error(502, "evaluation_failed", "evaluation is not configured")

    rubric = eval_mod.rubric_for_case(case)
    instructions, content, schema = eval_mod.build_model_input(lines, rubric)
    try:
        raw, usage = await asyncio.wait_for(evaluate_call(settings, instructions, content, schema),
                                            timeout=settings.eval_timeout_seconds)
    except (eval_adapter.EvalFailed, asyncio.TimeoutError) as exc:
        reason = str(exc) if isinstance(exc, eval_adapter.EvalFailed) else "model timeout"
        log.warning("evaluate lines=%d user_lines=%d status=502 duration_ms=%d reason=%s",
                    len(lines), n_user, (time.monotonic() - started) * 1000, reason)
        return _http_error(502, "evaluation_failed", "the evaluation could not be completed")
    items = eval_mod.build_items(raw, lines, rubric)
    log.info("evaluate lines=%d user_lines=%d covered=%d/%d status=200 duration_ms=%d in_tok=%s out_tok=%s",
             len(lines), n_user, sum(i["turn"] is not None for i in items), len(items),
             (time.monotonic() - started) * 1000, usage.get("input_tokens"), usage.get("output_tokens"))
    return JSONResponse({"patient_id": req.patient_id, "items": items})


@app.post("/generate-case")
async def post_generate_case(request: Request) -> JSONResponse:
    """Teacher tool: draft a new case from a description. Writes nothing; the teacher reviews, edits and saves via POST /cases."""
    started = time.monotonic()
    try:
        body = await request.json()
    except Exception:
        return _http_error(400, "bad_request", "body must be JSON")
    try:
        req = gen_mod.GenerateRequest.model_validate(body)
    except ValidationError:
        return _http_error(400, "bad_request", "expected vignette (20-4000 characters) and optional age, sex, "
                                               "persona (stoic_downplayer|anxious_talker|generic), difficulty")
    settings = settings_provider()
    if not settings.generate_model or not settings.openai_api_key:
        log.warning("generate-case status=502 reason=not configured")
        return _http_error(502, "generation_failed", "case generation is not configured")
    try:
        draft = await asyncio.wait_for(gen_mod.generate(req, settings, generate_call),
                                       timeout=settings.generate_timeout_seconds * 2 + 5)
    except gen_mod.DraftInvalid as exc:
        log.warning("generate-case status=422 problems=%d duration_ms=%d", len(exc.problems),
                    (time.monotonic() - started) * 1000)
        return JSONResponse(status_code=422, content={"error": {"code": "invalid_case",
                            "message": "the model did not produce a valid case", "problems": exc.problems}})
    except (gen_adapter.GenerationFailed, asyncio.TimeoutError) as exc:
        reason = str(exc) if isinstance(exc, gen_adapter.GenerationFailed) else "model timeout"
        log.warning("generate-case status=502 duration_ms=%d reason=%s", (time.monotonic() - started) * 1000, reason)
        return _http_error(502, "generation_failed", "the case could not be generated")
    except CaseLimitReached:
        return _http_error(409, "case_limit", "no free case id (max 100 cases)")
    log.info("generate-case status=200 lint_problems=%d duration_ms=%d in_tok=%s out_tok=%s", len(draft.problems),
             (time.monotonic() - started) * 1000, draft.usage.get("input_tokens"), draft.usage.get("output_tokens"))
    return JSONResponse({"case": draft.case, "problems": draft.problems,
                         "notice": "Generated by AI and not medically reviewed. A teacher must check it before saving."})


@app.post("/cases")
async def post_cases(request: Request) -> JSONResponse:
    """Save a reviewed case as the next free case_NN (any patient_id in the body is ignored). Only a case that passes
    the schema and the lint rules is written; it is served by GET /patients and /ws/session immediately."""
    try:
        body = await request.json()
    except Exception:
        return _http_error(400, "bad_request", "body must be JSON")
    if not isinstance(body, dict):
        return _http_error(400, "bad_request", "body must be a case object")
    candidate = {k: v for k, v in body.items() if k not in ("patient_id", "schema_version")}
    case, problems = gen_mod.check(candidate, "case_00", require_extras=False)  # placeholder id: only the content is checked here
    if case is None or problems:
        return JSONResponse(status_code=422, content={"error": {"code": "invalid_case",
                            "message": "the case is not valid", "problems": problems}})
    try:
        saved = save_case(case.model_dump(exclude_none=True))  # exactly what was checked (cleaned avoid_terms)
    except CaseLimitReached:
        return _http_error(409, "case_limit", "no free case id (max 100 cases)")
    log.info("save-case patient_id=%s status=201", saved.patient_id)
    return JSONResponse(status_code=201, content={"patient_id": saved.patient_id,
                                                   "public_card": saved.public_card.model_dump()})


@app.delete("/cases/{patient_id}")
def delete_saved_case(patient_id: str) -> Response:
    """Teacher tool: delete a saved case for good. The built-in patients are refused."""
    try:
        delete_case(patient_id)
    except InvalidPatientId:
        return _http_error(400, "bad_request", "invalid patient_id")
    except CaseProtected:
        return _http_error(403, "protected_case", "this built-in patient cannot be deleted")
    except CaseNotFound:
        return _http_error(404, "not_found", "unknown patient_id")
    log.info("delete-case patient_id=%s status=204", patient_id)
    return Response(status_code=204)


async def _reject(ws: WebSocket, code: str, message: str) -> None:
    try:
        await ws.send_json(session_mod.error_msg(code, message))
        await ws.close()
    except Exception:
        pass


@app.websocket("/ws/session")
async def ws_session(ws: WebSocket, patient_id: str = "", mode: str = "voice") -> None:
    await ws.accept()
    if mode not in ("voice", "text"):
        return await _reject(ws, "bad_message", "mode must be voice or text")
    try:
        case = load_case(patient_id)
    except InvalidPatientId:
        return await _reject(ws, "bad_message", "invalid patient_id")
    except CaseNotFound:
        return await _reject(ws, "not_found", "unknown patient_id")
    except ValueError:
        return await _reject(ws, "not_found", "patient case could not be loaded")
    if not session_mod.try_acquire():
        return await _reject(ws, "busy", "another session is already active")
    try:
        relay = session_mod.SessionRelay(ws, case, mode, settings_provider(), connect=upstream_connect)
        await relay.run()
    finally:
        session_mod.release()

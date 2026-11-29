"""Load patient cases from <repo root>/cases/{patient_id}.json."""
import json
import logging
import re
from pathlib import Path

from .models import PatientCase

log = logging.getLogger("medvox.cases")

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES_DIR = REPO_ROOT / "cases"
PATIENT_ID_RE = re.compile(r"^case_[0-9]{2}$")


class InvalidPatientId(ValueError):
    pass


class CaseNotFound(LookupError):
    pass


def load_case(patient_id: str, cases_dir: Path = CASES_DIR) -> PatientCase:
    if not isinstance(patient_id, str) or not PATIENT_ID_RE.fullmatch(patient_id):
        raise InvalidPatientId("patient_id must match case_NN")
    path = cases_dir / f"{patient_id}.json"
    if not path.is_file():
        raise CaseNotFound(patient_id)
    with path.open(encoding="utf-8") as f:
        case = PatientCase.model_validate(json.load(f))
    if case.patient_id != patient_id:
        raise ValueError(f"{path.name}: patient_id does not match file name")
    return case


def list_patient_ids(cases_dir: Path = CASES_DIR) -> list[str]:
    return sorted(p.stem for p in cases_dir.glob("case_*.json") if PATIENT_ID_RE.fullmatch(p.stem))


def list_patients(cases_dir: Path = CASES_DIR) -> list[dict]:
    """Frontend-safe listing: patient_id and public_card only. A file that cannot be loaded is left out."""
    out = []
    for pid in list_patient_ids(cases_dir):
        try:
            case = load_case(pid, cases_dir)
        except (OSError, ValueError, CaseNotFound) as exc:
            log.warning("case %s left out: %s", pid, type(exc).__name__)  # never the text: it can quote case facts
            continue
        out.append({"patient_id": case.patient_id, "public_card": case.public_card.model_dump()})
    return out


class CaseLimitReached(Exception):
    """All case_00 .. case_99 ids are taken."""


def next_patient_id(cases_dir: Path = CASES_DIR) -> str:
    taken = set(list_patient_ids(cases_dir))
    for n in range(100):
        pid = f"case_{n:02d}"
        if pid not in taken:
            return pid
    raise CaseLimitReached("no free case id")


def save_case(data: dict, cases_dir: Path = CASES_DIR) -> PatientCase:
    """Validate data, give it the next free case_NN (any patient_id in data is ignored) and write the file.

    Raises pydantic.ValidationError for an invalid case. Never overwrites an existing file."""
    for _ in range(100):
        pid = next_patient_id(cases_dir)
        case = PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": pid})
        path = cases_dir / f"{pid}.json"
        payload = (json.dumps(case.model_dump(exclude_none=True), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            f = path.open("xb")  # "x": fails instead of overwriting (a concurrent save)
        except FileExistsError:
            continue
        try:
            with f:
                f.write(payload)
        except OSError:
            path.unlink(missing_ok=True)  # never leave half a case behind
            raise
        return case
    raise CaseLimitReached("no free case id")

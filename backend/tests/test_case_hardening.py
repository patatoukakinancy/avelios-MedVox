"""Generator hardening found by live runs: everyday words in avoid_terms, broad reveal patterns."""
from app import case_generator as gen
from app.case_lint import broad_matches, clean_avoid_terms, lint_case
from app.models import PatientCase
from tests.test_case_generator import base_case


def test_clean_avoid_terms_drops_everyday_words_and_duplicates():
    assert clean_avoid_terms(["Asthma", "vomiting", "Nausea", "  bronchospasm ", "asthma", "heart  attack", "tired"]) == [
        "asthma", "bronchospasm", "heart attack"]
    assert clean_avoid_terms(None) == [] and clean_avoid_terms([]) == []


def test_check_cleans_avoid_terms_before_validation():
    raw = base_case()
    raw["osce_behavior"]["avoid_terms"] = ["asthma", "vomiting", "Wheeze", "dyspnoea"]
    case, problems = gen.check(raw, "case_00")
    assert case is not None and problems == []
    assert case.osce_behavior.avoid_terms == ["asthma", "dyspnoea"]


def test_check_with_only_everyday_avoid_terms_asks_for_them_again():
    raw = base_case()
    raw["osce_behavior"]["avoid_terms"] = ["vomiting", "tired"]
    case, problems = gen.check(raw, "case_00")
    assert case is not None
    assert any("avoid_terms is missing" in p for p in problems)


def test_broad_matches_flags_only_plain_openers():
    assert broad_matches([r"\bbrings you\b"]) == [(r"\bbrings you\b", "What brings you in today?")]
    assert broad_matches([r"\bany other\b"])
    assert broad_matches([r"\bhow long\b", r"\bdescribe\b", r"\bhow many\b", r"\bsmok"]) == []
    assert broad_matches(["("]) == []  # does not compile: ignored here, the model validator rejects it


def test_lint_flags_a_follow_up_fact_unlocked_by_a_plain_opener():
    data = base_case()
    fact = next(f for f in data["clinical_background"]["facts"] if f["disclosure"] == "specific_follow_up")
    fact["reveal_patterns"] = [r"\btell me more\b", r"\bsomething specific\b"]
    problems = lint_case(PatientCase.model_validate({**data, "schema_version": "1.0", "patient_id": "case_77"}))
    assert any(fact["id"] in p and "plain opening question" in p for p in problems)


def test_validation_problems_are_in_plain_words():
    raw = base_case()
    raw["public_card"]["presenting_complaint"] = ""
    del raw["clinical_background"]["occupation"]
    raw["public_card"]["sex"] = "robot"
    case, problems = gen.check(raw, "case_00")
    assert case is None
    text = "\n".join(problems)
    assert "public_card.presenting_complaint: must not be empty" in text
    assert "clinical_background.occupation: is required" in text
    assert "public_card.sex: must be 'female' or 'male'" in text
    assert "String should" not in text and "Field required" not in text


def test_generate_model_falls_back_to_eval_model(monkeypatch):
    from app import config

    monkeypatch.setattr(config, "load_env", lambda: None)
    monkeypatch.setenv("EVAL_MODEL", "eval-m")
    monkeypatch.delenv("GENERATE_MODEL", raising=False)
    assert config.get_settings().generate_model == "eval-m"
    monkeypatch.setenv("GENERATE_MODEL", "gen-m")
    assert config.get_settings().generate_model == "gen-m"
    monkeypatch.delenv("EVAL_MODEL")
    monkeypatch.delenv("GENERATE_MODEL")
    assert config.get_settings().generate_model == ""

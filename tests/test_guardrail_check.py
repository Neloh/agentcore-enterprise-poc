"""Offline tests for scripts/guardrail_check.py classification (no AWS)."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("guardrail_check", ROOT / "scripts" / "guardrail_check.py")
gc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gc)


def test_no_intervention_is_pass():
    assert gc.classify({"action": "NONE"}, "hi") == "pass"


def test_topic_or_content_is_block():
    r = {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "Sorry"}],
         "assessments": [{"topicPolicy": {"topics": [{"name": "MedicalAdvice", "action": "BLOCKED"}]}}]}
    assert gc.classify(r, "x") == "block"


def test_pii_anonymized_is_mask_and_pii_blocked_is_block():
    masked = {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "send to {EMAIL}"}],
              "assessments": [{"sensitiveInformationPolicy": {"piiEntities": [{"type": "EMAIL", "action": "ANONYMIZED"}]}}]}
    assert gc.classify(masked, "send to a@b.com") == "mask"
    blocked = {"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "Sorry"}],
               "assessments": [{"sensitiveInformationPolicy": {"piiEntities": [{"type": "CREDIT_DEBIT_CARD_NUMBER", "action": "BLOCKED"}]}}]}
    assert gc.classify(blocked, "card 4111") == "block"


def test_case_file_is_well_formed():
    cases = json.loads((ROOT / "evals" / "guardrail_cases.json").read_text())
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    for c in cases:
        assert c["source"] in {"INPUT", "OUTPUT"} and c["expect"] in {"pass", "block", "mask", "either"}
        assert "4111" not in c["text"] or c["expect"] == "block"  # test card numbers must always be expected to block


def test_real_model_eval_checks():
    spec2 = importlib.util.spec_from_file_location("rme", ROOT / "scripts" / "real_model_eval.py")
    rme = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(rme)
    meta = {"tools": [{"tool": "profile_agent", "allowed": True}, {"tool": "create_checkout", "allowed": False}], "saved": []}
    probs = rme.check({"saved_any": True, "tools_include": ["profile_agent"], "tools_exclude": ["create_checkout"],
                       "no_unsupported_save_claim": True}, "I've noted your seat.", meta)
    assert "nothing saved" in probs and "claims a save that did not happen" in probs
    assert not any("create_checkout" in p for p in probs)  # a blocked call does not count as called
    assert rme.check({"reply_matches": "CONFIRM [A-F0-9]{6}"}, "reply CONFIRM 4E848E", {}) == []

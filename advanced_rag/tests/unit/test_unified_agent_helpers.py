"""Unit tests for the unified agent's pure helpers (plan parsing, answer inject)."""

from app.services.unified_agent_service import UnifiedAgentService, ANSWER_TOKEN


def test_parse_json_plain():
    d = UnifiedAgentService._parse_json('{"needs_rag": true, "actions": []}')
    assert d["needs_rag"] is True
    assert d["actions"] == []


def test_parse_json_strips_code_fence():
    raw = '```json\n{"needs_rag": false, "actions": []}\n```'
    d = UnifiedAgentService._parse_json(raw)
    assert d["needs_rag"] is False


def test_parse_json_tolerates_raw_newlines():
    raw = '{"body": "line1\nline2"}'  # real newline inside a JSON string
    d = UnifiedAgentService._parse_json(raw)
    assert "line1" in d["body"]


def test_inject_answer_replaces_placeholder():
    actions = [{
        "provider": "gmail",
        "action": "send_email",
        "params": {"to": "a@b.com", "body": ANSWER_TOKEN},
    }]
    steps = UnifiedAgentService._inject_answer(actions, "THE ANSWER")
    assert steps[0]["params"]["body"] == "THE ANSWER"
    assert steps[0]["params"]["to"] == "a@b.com"


def test_inject_answer_handles_nested_values():
    actions = [{
        "provider": "sheets",
        "action": "write_range",
        "params": {"values": [[ANSWER_TOKEN, "x"]]},
    }]
    steps = UnifiedAgentService._inject_answer(actions, "V")
    assert steps[0]["params"]["values"][0][0] == "V"

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.worker.trading.ai_advisor.gemini_advisor import GeminiAdvisor


class _FakeSchema(BaseModel):
    decision: str
    confidence: float
    reasoning: str


def test_parse_prefers_parsed_payload():
    reasoning_text = "volume increased"
    response = SimpleNamespace(
        parsed=_FakeSchema(decision="buy", confidence=0.82, reasoning=reasoning_text),
        text='{"decision":"hold","confidence":0.1,"reasoning":"ignore"}',
    )

    result = GeminiAdvisor._parse(response, _FakeSchema)

    assert result.decision == "buy"
    assert result.confidence == 0.82
    assert result.reasoning == reasoning_text


def test_parse_parses_json_code_block():
    response = SimpleNamespace(
        parsed=None,
        text='```json\n{"decision":"sell","confidence":0.61,"reasoning":"이탈 신호"}\n```',
    )

    result = GeminiAdvisor._parse(response, _FakeSchema)

    assert result.decision == "sell"
    assert result.confidence == 0.61
    assert result.reasoning == "이탈 신호"


def test_parse_raises_on_truncated_json():
    response = SimpleNamespace(
        parsed=None,
        text='{"decision": "hold",',
    )

    with pytest.raises(Exception):
        GeminiAdvisor._parse(response, _FakeSchema)

from types import SimpleNamespace

import pytest

from app.worker.engine.ai_advisor.gemini_advisor import GeminiAdvisor


def test_extract_result_prefers_parsed_payload():
    response = SimpleNamespace(
        parsed={"decision": "buy", "confidence": 0.82, "reasoning": "거래량 증가"},
        text='{"decision":"hold","confidence":0.1,"reasoning":"ignore"}',
        candidates=[],
    )

    result = GeminiAdvisor._extract_result(response)

    assert result.decision == "buy"
    assert result.confidence == 0.82
    assert result.reasoning == "거래량 증가"


def test_extract_result_parses_json_code_block():
    response = SimpleNamespace(
        parsed=None,
        text='```json\n{"decision":"sell","confidence":0.61,"reasoning":"이탈 신호"}\n```',
        candidates=[],
    )

    result = GeminiAdvisor._extract_result(response)

    assert result.decision == "sell"
    assert result.confidence == 0.61
    assert result.reasoning == "이탈 신호"


def test_extract_result_raises_on_truncated_json():
    response = SimpleNamespace(
        parsed=None,
        text='{"decision": "hold",',
        candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
    )

    with pytest.raises(Exception):
        GeminiAdvisor._extract_result(response)

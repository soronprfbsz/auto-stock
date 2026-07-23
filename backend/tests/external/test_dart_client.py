import io
import zipfile

import pytest

import app.external.dart.client as client_module
from app.external.dart.client import DartClient
from app.external.dart.rate_limit import DartCircuitOpenError


def _make_zip(files: dict[str, str]) -> bytes:
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return bio.getvalue()


def test_extract_best_document_text_prefers_real_body():
    client = DartClient(api_key="test")
    content = _make_zip(
        {
            "meta.xml": "<root><title>메타</title></root>",
            "body.xml": (
                "<html><body>자기주식 취득 결정 회사는 주주가치 제고를 위해 "
                "취득예정금액 123억원 규모의 자기주식을 취득하기로 결정했다. "
                "취득목적은 주가안정 및 주주가치 제고이며, 자기주식 취득 일정은 "
                "이사회 결의일 다음 영업일부터 시작되어 3개월 이내에 완료된다. "
                "취득방법은 유가증권시장을 통한 직접 취득이며, 취득가격은 "
                "이사회 결의일 전일 종가를 기준으로 한다. 취득예정주식수는 "
                "보통주 100만주이며, 취득예정기간 동안 분할 매수를 통해 "
                "시장 충격을 최소화한다는 방침이다.</body></html>"
            ),
        }
    )

    text = client._extract_best_document_text(content)

    assert "취득예정금액 123억원" in text
    assert "주주가치 제고" in text


@pytest.mark.asyncio
async def test_get_disclosure_summary_combines_structured_and_body(monkeypatch):
    client = DartClient(api_key="test")

    async def fake_structured(rcept_no: str, report_nm: str, rcept_dt: str) -> str:
        assert report_nm == "자기주식 취득 결정"
        return "자기주식 취득 결정. 취득예정금액 150.0억원. 취득목적 주가안정."

    async def fake_body(rcept_no: str) -> str:
        return "공시 본문에는 자기주식 취득 일정과 취득방법이 기재되어 있다."

    monkeypatch.setattr(client, "_get_structured_disclosure_summary", fake_structured)
    monkeypatch.setattr(client, "get_document_summary", fake_body)

    summary = await client.get_disclosure_summary("20260407000001", "자기주식 취득 결정", "20260407")

    assert "취득예정금액 150.0억원" in summary
    assert "취득방법" in summary


@pytest.mark.asyncio
async def test_build_contract_summary_uses_latest_revenue(monkeypatch):
    client = DartClient(api_key="test")

    async def fake_revenue(corp_code: str, base_year: int) -> float | None:
        assert corp_code == "00123456"
        assert base_year == 2026
        return 200_000_000_000

    monkeypatch.setattr(client, "_get_latest_revenue", fake_revenue)

    summary = await client._build_contract_summary(
        "00123456",
        "단일판매ㆍ공급계약체결",
        "20260407",
        "공급계약금액 500억원 규모의 신규계약 체결",
    )

    assert "계약금액 약 500.0억원" in summary
    assert "최근 매출액 대비 약 25.0%" in summary


def test_build_earnings_summary_uses_turnaround_hint():
    summary = DartClient._build_earnings_summary(
        "영업(잠정)실적(공정공시)",
        "영업이익이 흑자 전환하였습니다.",
    )

    assert "흑자전환" in summary


class _SpyLimiter:
    """dart_limiter 대역 — get_document_summary 가 성공/실패 중 무엇을 기록하는지 증명."""

    def __init__(self) -> None:
        self.acquire_calls = 0
        self.success_calls = 0
        self.failure_calls = 0

    async def acquire(self) -> None:
        self.acquire_calls += 1

    def record_success(self) -> None:
        self.success_calls += 1

    def record_failure(self) -> None:
        self.failure_calls += 1


@pytest.mark.asyncio
async def test_get_document_summary_short_200_body_is_not_counted_as_transport_failure(monkeypatch):
    """200 + 짧은 본문("이 rcept_no 엔 다운로드 가능한 원문 없음")은 데이터 상태지 전송
    실패가 아니다. record_failure() 로 세면 같은 싱글턴을 공유하는 free_issue/swing
    스캔의 서킷을 부당하게 열 수 있다."""
    spy = _SpyLimiter()
    monkeypatch.setattr(client_module, "dart_limiter", spy)

    class _FakeResponse:
        status_code = 200
        content = b"short"  # 100바이트 미만

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self) -> "_FakeAsyncClient":
            return self

        async def __aexit__(self, *args) -> bool:
            return False

        async def get(self, url, params=None):
            return _FakeResponse()

    monkeypatch.setattr(client_module.httpx, "AsyncClient", _FakeAsyncClient)

    client = DartClient(api_key="test")
    result = await client.get_document_summary("20260407000001")

    assert result == ""
    assert spy.failure_calls == 0
    assert spy.success_calls == 1


@pytest.mark.asyncio
async def test_search_disclosures_propagates_circuit_open(monkeypatch):
    """서킷 오픈은 '검색 결과 없음([])'으로 흡수되면 안 된다."""
    client = DartClient(api_key="test")

    async def fake_get_json(self, path, params):
        raise DartCircuitOpenError("서킷 오픈 — DART IP 차단 의심")

    monkeypatch.setattr(DartClient, "_get_json", fake_get_json)

    with pytest.raises(DartCircuitOpenError):
        await client.search_disclosures(bgn_de="20260101")

import pytest

from app.external.dart.fundamentals import DartFundamentalsClient, DartQuotaExceededError


@pytest.mark.asyncio
async def test_fetch_statement_lines_falls_back_to_ofs(monkeypatch):
    calls = []

    async def fake_get_json(self, path, params):
        calls.append(params["fs_div"])
        if params["fs_div"] == "CFS":
            return {"status": "013"}  # 연결 없음
        return {
            "status": "000",
            "list": [
                {"account_id": "ifrs-full_Equity", "account_nm": "자본총계", "sj_div": "BS", "thstrm_amount": "500"},
            ],
        }

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    lines, fs_div, status = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert calls == ["CFS", "OFS"]
    assert status == "000"
    assert fs_div == "OFS"
    assert lines[0].account_nm == "자본총계"


@pytest.mark.asyncio
async def test_fetch_statement_lines_prefers_cfs(monkeypatch):
    async def fake_get_json(self, path, params):
        assert params["fs_div"] == "CFS"
        return {
            "status": "000",
            "list": [
                {"account_id": "ifrs-full_Revenue", "account_nm": "매출액", "sj_div": "IS", "thstrm_amount": "1000"},
            ],
        }

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    lines, fs_div, _ = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert fs_div == "CFS"
    assert lines[0].account_nm == "매출액"


@pytest.mark.asyncio
async def test_fetch_statement_lines_no_key_returns_empty(monkeypatch):
    async def fake_get_json(self, path, params):
        raise AssertionError("_get_json must not be called when api_key is None")

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key=None)
    lines, fs_div, status = await client.fetch_statement_lines("x", "2023", "11011")
    assert lines == [] and fs_div == "" and status == ""


@pytest.mark.asyncio
async def test_fetch_methods_swallow_malformed_payload(monkeypatch):
    async def fake_get_json(self, path, params):
        return {"status": "000", "list": [123, "x"]}

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")

    lines, fs_div, _ = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert (lines, fs_div) == ([], "")

    shares = await client.fetch_shares_outstanding("00126380", "2023", "11011")
    assert shares is None

    dividend = await client.fetch_dividend("00126380", "2023", "11011")
    assert dividend == {"dps": None, "total_dividend": None, "payout_ratio": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["020", "021"])
async def test_fetch_statement_lines_raises_on_quota_exhaustion(monkeypatch, status):
    """한도 초과(020/021)를 '데이터 없음'으로 흘리면 잘린 백필이 성공처럼 보인다."""

    async def fake_get_json(self, path, params):
        return {"status": status, "message": "사용한도를 초과하였습니다."}

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    with pytest.raises(DartQuotaExceededError):
        await client.fetch_statement_lines("00126380", "2023", "11011")


@pytest.mark.asyncio
async def test_fetch_shares_and_dividend_raise_on_quota_exhaustion(monkeypatch):
    async def fake_get_json(self, path, params):
        return {"status": "020", "message": "사용한도를 초과하였습니다."}

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    with pytest.raises(DartQuotaExceededError):
        await client.fetch_shares_outstanding("00126380", "2023", "11011")
    with pytest.raises(DartQuotaExceededError):
        await client.fetch_dividend("00126380", "2023", "11011")


@pytest.mark.asyncio
async def test_fetch_statement_lines_surfaces_no_data_status(monkeypatch):
    """'보고서 없음(013)'과 '호출 자체 실패('')'를 스킵 로그에서 구분할 수 있어야 한다."""

    async def fake_get_json(self, path, params):
        return {"status": "013", "message": "조회된 데이타가 없습니다."}

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    lines, fs_div, status = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert (lines, fs_div, status) == ([], "", "013")

    async def boom(self, path, params):
        raise RuntimeError("network down")

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", boom)
    assert (await client.fetch_statement_lines("00126380", "2023", "11011")) == ([], "", "")


@pytest.mark.asyncio
async def test_fetch_statement_lines_does_not_leak_stale_status_when_later_attempt_errors(monkeypatch):
    """CFS 가 013(보고서없음)을 관측한 뒤 OFS 호출이 네트워크 오류로 실패하면,
    최종 status 는 CFS 의 013 을 그대로 물려받으면 안 된다 — OFS 자체 실패가
    "보고서 없음(status=013)"으로 오분류돼 스킵 로그가 원인을 오도한다."""
    calls = []

    async def fake_get_json(self, path, params):
        calls.append(params["fs_div"])
        if params["fs_div"] == "CFS":
            return {"status": "013", "message": "조회된 데이타가 없습니다."}
        raise RuntimeError("network down")

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    lines, fs_div, status = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert calls == ["CFS", "OFS"]
    assert lines == []
    assert status != "013"

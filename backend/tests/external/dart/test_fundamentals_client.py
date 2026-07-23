import pytest

from app.external.dart.fundamentals import DartFundamentalsClient


class _FakeResp:
    def __init__(self, json_data=None, content=b""):
        self._json = json_data or {}
        self.content = content
        self.status_code = 200

    def json(self):
        return self._json

    def raise_for_status(self):
        pass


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
    lines, fs_div = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert calls == ["CFS", "OFS"]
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
    lines, fs_div = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert fs_div == "CFS"
    assert lines[0].account_nm == "매출액"


@pytest.mark.asyncio
async def test_fetch_statement_lines_no_key_returns_empty():
    client = DartFundamentalsClient(api_key=None)
    lines, fs_div = await client.fetch_statement_lines("x", "2023", "11011")
    assert lines == [] and fs_div == ""

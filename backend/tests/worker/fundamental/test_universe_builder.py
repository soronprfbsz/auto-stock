from app.worker.fundamental.universe_builder import select_universe


def test_select_universe_ranks_by_market_cap_desc_and_caps_top_n():
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3"}
    caps = {"005930": 5_000_000, "000660": 3_000_000, "035720": 1_000_000}
    result = select_universe(corp_map, caps, top_n=2)
    assert [r["stock_code"] for r in result] == ["005930", "000660"]
    assert result[0]["corp_code"] == "C1"
    assert result[0]["market_cap_oku"] == 5_000_000


def test_select_universe_skips_stocks_without_corp_code_or_cap():
    corp_map = {"005930": "C1"}
    caps = {"005930": 5_000_000, "999999": 9_999_999}  # 999999 는 corp_map 에 없음
    result = select_universe(corp_map, caps, top_n=10)
    assert [r["stock_code"] for r in result] == ["005930"]

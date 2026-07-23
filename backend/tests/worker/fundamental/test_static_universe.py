from app.worker.fundamental.static_universe import rank_by_size


def test_rank_by_size_ranks_desc_and_caps_at_top_n():
    sizes = {"005930": 5_000_000, "000660": 3_000_000, "035720": 1_000_000}
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3"}
    result = rank_by_size(sizes, corp_map, names={}, top_n=2)
    assert [r["stock_code"] for r in result] == ["005930", "000660"]
    assert result[0]["corp_code"] == "C1"


def test_rank_by_size_breaks_ties_by_stock_code_asc():
    sizes = {"000660": 1_000_000, "005930": 1_000_000, "035720": 1_000_000}
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3"}
    result = rank_by_size(sizes, corp_map, names={}, top_n=10)
    assert [r["stock_code"] for r in result] == ["000660", "005930", "035720"]


def test_rank_by_size_skips_missing_corp_map_and_nonpositive_sizes():
    sizes = {"005930": 5_000_000, "999999": 9_999_999, "000660": 0, "035720": -100, "051910": None}
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3", "051910": "C4"}  # 999999 missing from corp_map
    result = rank_by_size(sizes, corp_map, names={}, top_n=10)
    assert [r["stock_code"] for r in result] == ["005930"]


def test_rank_by_size_market_cap_oku_none_and_name_populated():
    sizes = {"005930": 5_000_000, "000660": 3_000_000}
    corp_map = {"005930": "C1", "000660": "C2"}
    names = {"005930": "삼성전자"}  # 000660 이름 미확인
    result = rank_by_size(sizes, corp_map, names=names, top_n=10)
    assert result[0]["market_cap_oku"] is None
    assert result[0]["name"] == "삼성전자"
    assert result[1]["market_cap_oku"] is None
    assert result[1]["name"] is None
    assert result[0]["market"] is None

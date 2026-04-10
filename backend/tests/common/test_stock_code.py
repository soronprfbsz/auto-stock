from app.common.stock.code import normalize_stock_code


def test_normalize_stock_code_strips_market_prefix():
    assert normalize_stock_code("Q530107") == "530107"
    assert normalize_stock_code("A005930") == "005930"


def test_normalize_stock_code_keeps_regular_code():
    assert normalize_stock_code("005930") == "005930"
    assert normalize_stock_code(" 005930 ") == "005930"

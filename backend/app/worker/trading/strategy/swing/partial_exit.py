"""다단계 분할익절 순수 로직.

swing 청산(`engine._check_exits`)에서 분리한 매도량 계산. 과매도 방지를 위해
원수량(orig_qty) 기준으로 단계별 비율을 누적 적용하고, 보유수량으로 클램프한다.

레벨 예) swing_ma20_pullback: [(0.01, 0.25), (0.02, 0.25), (0.03, 0.25)]
  = +1/+2/+3%에서 각각 원수량의 25%씩. 잔여 25%는 take_profit(+5%)에서 전량익절.
형제 swing: [(0.06, 0.5)] — 단일 레벨도 동일 함수로 처리.
"""


def compute_partial_sell(
    pnl_pct: float,
    levels: list[tuple[float, float]],
    levels_done: int,
    orig_qty: int,
    current_qty: int,
    take_profit: float,
) -> tuple[int, int] | None:
    """도달한 분할 레벨까지의 매도 수량을 계산.

    Args:
        pnl_pct: 현재 손익률(분수). levels/take_profit과 동일 단위.
        levels: (임계 pnl, 원수량 대비 매도비율) 오름차순 리스트.
        levels_done: 이미 완료한 분할 레벨 수.
        orig_qty: 최초 매수 수량(분할 비율의 기준).
        current_qty: 현재 보유 수량(클램프 상한).
        take_profit: 전량익절 임계 — 이상이면 분할 대신 전량익절(호출부 처리)이므로 None.

    Returns:
        (sell_qty, new_levels_done) 또는 매도 불필요 시 None.
    """
    if not levels or pnl_pct >= take_profit:
        return None
    qualified = sum(1 for pct, _ in levels if pnl_pct >= pct)
    if qualified <= levels_done:
        return None
    frac = sum(levels[i][1] for i in range(levels_done, qualified))
    sell_qty = max(1, round(orig_qty * frac))
    sell_qty = min(sell_qty, current_qty)
    if sell_qty <= 0:
        return None
    return sell_qty, qualified


def partial_levels_done_from_sold(
    total_sold: int,
    orig_qty: int,
    levels: list[tuple[float, float]],
) -> int:
    """재시작 복원: 매수 이후 누적 매도수량으로 완료된 분할 레벨 수를 역산.

    누적 매도비율(total_sold/orig_qty)이 각 레벨의 누적 비율 이상이면 그 레벨까지 완료.
    주 단위 정수화·부분체결로 1주 미만 모자란 경우를 흡수하도록 tolerance=1주(1/orig_qty).
    복원에서 done을 과다 인식하면 그 레벨을 재매도하지 않아(under-sell) 안전한 방향이다.
    """
    if orig_qty <= 0 or not levels or total_sold <= 0:
        return 0
    sold_frac = total_sold / orig_qty
    tolerance = 1.0 / orig_qty  # 1주 오차 흡수
    cumulative = 0.0
    done = 0
    for _, ratio in levels:
        cumulative += ratio
        if sold_frac + tolerance >= cumulative:
            done += 1
        else:
            break
    return done

"""스캘핑 청산룰 반사실적(counterfactual) 시뮬레이터.

실제 틱 청산룰(tick_exit_rules.py)을 +60/+120/+180s 전진 가격 스냅샷에 재생하여
각 신호의 가상 실현 손익률과 청산 사유를 라벨링한다.
임계값 스윕 분석(나중 태스크)에서 사용할 핵심 라벨 함수.
"""

EXIT_PARAMS = {
    "orderbook_imbalance": (210, 0.012, -0.006),
    "range_bottom_entry": (270, 0.018, -0.009),
    "strength_surge": (180, 0.012, -0.006),
    "tick_impulse": (240, 0.012, -0.006),
    "volume_spike": (270, 0.020, -0.010),
}
_DEFAULT = (180, 0.012, -0.006)
BE_PLUS_SEC = 90.0
BE_PLUS_PCT = 0.008


def simulate_exit_pnl(
    primary_signal: str, entry_price: float, fwd: dict[int, float | None]
) -> dict:
    """forward path에 청산룰 재생 → {pnl_pct, exit_reason, exit_sec}. fwd: {60: price|None, 120:..., 180:...}.

    유효 forward point가 하나도 없으면(모두 None 또는 entry_price<=0) exit_sec=0으로 timeout 반환.
    """
    timeout_sec, tp_pct, sl_pct = EXIT_PARAMS.get(primary_signal, _DEFAULT)
    last_pct, last_sec = 0.0, 0
    for sec in (60, 120, 180):
        price = fwd.get(sec)
        if price is None or entry_price <= 0:
            continue
        pct = (price - entry_price) / entry_price
        last_pct, last_sec = pct, sec
        if pct <= sl_pct:
            return {"pnl_pct": sl_pct, "exit_reason": "stop_loss", "exit_sec": sec}
        if pct >= tp_pct:
            return {"pnl_pct": tp_pct, "exit_reason": "take_profit", "exit_sec": sec}
        if sec >= BE_PLUS_SEC and pct >= BE_PLUS_PCT:
            return {"pnl_pct": pct, "exit_reason": "be_plus", "exit_sec": sec}
        if sec >= timeout_sec:
            return {"pnl_pct": pct, "exit_reason": "timeout", "exit_sec": sec}
    return {"pnl_pct": last_pct, "exit_reason": "timeout", "exit_sec": last_sec}


def sweep_threshold(
    signals: list[dict], feature: str, candidates: list[float]
) -> list[dict]:
    """각 후보 임계값에 대해 feature>=threshold인 신호만 남겼을 때의 집계."""
    out = []
    for th in candidates:
        kept = [s for s in signals if s.get(feature) is not None and s[feature] >= th]
        n = len(kept)
        win = sum(1 for s in kept if s["pnl_pct"] > 0)
        out.append(
            {
                "threshold": th,
                "kept": n,
                "win_rate": win / n if n else 0.0,
                "pnl_sum": sum(s["pnl_pct"] for s in kept),
            }
        )
    return out

"""외부 호환 shim — 실제 구현은 executor.global_risk_manager에 있음."""

from app.worker.trading.executor.global_risk_manager import *  # noqa: F401,F403
from app.worker.trading.executor.global_risk_manager import GlobalRiskManager  # noqa: F401

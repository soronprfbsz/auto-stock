"""외부 호환 shim — 실제 구현은 executor.entry_selector에 있음."""

from app.worker.trading.executor.entry_selector import *  # noqa: F401,F403
from app.worker.trading.executor.entry_selector import (  # noqa: F401
    GROUP_1,
    GROUP_2,
    EntryRepresentativeSelector,
)

import pytest

from app.common.seeds import reset_to_defaults


class _Config:
    def __init__(
        self,
        name,
        display_name="old",
        category="strategy",
        config=None,
        is_active=False,
        color=None,
        sort_order=99,
        scan_tag=None,
    ):
        self.name = name
        self.display_name = display_name
        self.category = category
        self.config = config or {"strategy_type": "daytrading", "risk": {"daily_max_loss_rate": -0.03}}
        self.is_active = is_active
        self.color = color
        self.sort_order = sort_order
        self.scan_tag = scan_tag


class _ScalarResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return self._items


class _FakeDB:
    def __init__(self, existing):
        self._existing = existing
        self.added = []
        self.commits = 0

    async def execute(self, _stmt):
        return _ScalarResult(self._existing)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1


# 2026-05-27: 구 scalping·scalping_morning 시드 제거(scalping_vwap로 대체). reset 메커니즘
# 검증 예시를 안정적인 daytrading_strategy 로 재타겟. (scalping_vwap 시드 검증은 별도.)
@pytest.mark.asyncio
async def test_reset_defaults_updates_existing_config_in_place():
    existing = _Config(name="daytrading_strategy", display_name="legacy", is_active=False)
    db = _FakeDB([existing])

    await reset_to_defaults(db)

    assert db.commits == 1
    assert existing.display_name == "데이트레이딩"
    # 시드 is_active=True 이므로 reset 시 활성으로 복원된다 (in-place 갱신 확인).
    assert existing.is_active is True
    assert existing.config["strategy_type"] == "daytrading"
    assert existing.config["max_holdings"] == 3
    assert existing.config["capital_allocation_pct"] == 0.10
    assert existing.config["exit_rules"]["take_profit"]["pct"] == 0.045
    assert existing.config["entry_filters"]["max_rsi"] == 75
    assert existing.config["risk"]["max_concurrent_holdings"] == 3


@pytest.mark.asyncio
async def test_reset_defaults_adds_missing_seed_configs():
    db = _FakeDB([])

    await reset_to_defaults(db)

    assert db.commits == 1
    assert any(cfg.name == "daytrading_strategy" for cfg in db.added)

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
        self.config = config or {"strategy_type": "scalping", "risk": {"daily_max_loss_rate": -0.03}}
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


@pytest.mark.asyncio
async def test_reset_defaults_updates_existing_config_in_place():
    existing = _Config(name="scalping_strategy", display_name="legacy", is_active=True)
    db = _FakeDB([existing])

    await reset_to_defaults(db)

    assert db.commits == 1
    assert existing.display_name == "스캘핑"
    # 2026-05-27: scalping은 scalping_morning(오전 눌림목/VWAP) 전략으로 대체·운영 중단.
    # 시드 is_active=False 이므로 reset 시에도 비활성으로 복원된다.
    assert existing.is_active is False
    assert existing.config["min_data_length"] == 5
    assert existing.config["risk"]["daily_max_loss_rate"] == -0.10
    # 2026-05-15 분석 후 적용된 trailing stop / blacklist TTL override 가 reset 으로
    # 복원되어야 함 — 신규 환경/reset 시 운영 동작과 자동 일치.
    assert existing.config["tick_exit"]["trailing_stop_activation_pct"] == 0.012
    assert existing.config["tick_exit"]["trailing_stop_drop_pct"] == 0.005
    assert existing.config["tick_screening"]["blacklist_ttl_min"]["low_tick_rate"] == 0
    # 2026-05-15 휴림로봇 사고 — 떨어지는 칼날 단독 차단 + cap 3 회귀 방지.
    assert existing.config["tick_screening"]["max_drop_from_high_single_pct"] == -0.07
    assert existing.config["max_daily_entries_per_stock"] == 3


@pytest.mark.asyncio
async def test_reset_defaults_adds_missing_seed_configs():
    db = _FakeDB([])

    await reset_to_defaults(db)

    assert db.commits == 1
    assert any(cfg.name == "scalping_strategy" for cfg in db.added)

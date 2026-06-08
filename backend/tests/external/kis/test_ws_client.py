"""KisWebSocketClient.connect should_continue 게이트 테스트."""

import pytest

from app.external.kis.ws_client import KisWebSocketClient


class _FakeAuth:
    """get_approval_key 호출 횟수만 세는 최소 가짜 auth."""

    is_real = True

    def __init__(self) -> None:
        self.approval_calls = 0

    async def get_approval_key(self) -> str:
        self.approval_calls += 1
        return "dummy-approval-key"


@pytest.mark.asyncio
async def test_connect_exits_without_kis_contact_when_should_continue_false():
    """장외/비영업일(should_continue=False)이면 connect 가 KIS 접촉 없이 즉시 종료한다."""
    auth = _FakeAuth()
    client = KisWebSocketClient(auth)

    async def _noop(_msg: dict) -> None:
        return None

    # should_continue 가 False → 무한 재접속 루프 진입 전 return 되어야 함
    await client.connect(_noop, should_continue=lambda: False)

    assert auth.approval_calls == 0  # 접속키 발급(=KIS 접촉) 시도 없음
    assert client.is_connected is False


def test_max_reconnect_delay_raised_to_throttle_blocked_retries():
    """지속 실패 시 재시도 폭주 방지를 위해 backoff 상한이 60초 초과로 상향됐다."""
    client = KisWebSocketClient(_FakeAuth())
    assert client._max_reconnect_delay >= 300.0

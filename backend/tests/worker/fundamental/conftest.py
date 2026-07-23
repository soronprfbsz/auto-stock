"""tests/worker/fundamental 전용 db_session.

tests/domains/fundamental/conftest.py 의 5테이블 인메모리 SQLite 픽스처를 그대로 재사용한다
(worker 는 domains 리포지토리를 통해 같은 fundamental 테이블에 쓰므로 동일 스키마가 필요).
전체 fixture 본문을 복붙하지 않고 import 로만 노출한다.
"""

from tests.domains.fundamental.conftest import db_session  # noqa: F401


class LogRecorder:
    """structlog 로거 대역 — 스킵/중단 로그를 (level, event, 필드)로 기록해 검사한다."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict]] = []

    def __getattr__(self, level: str):
        def _log(event, **kw):
            self.events.append((level, event, kw))

        return _log

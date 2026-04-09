"""앱 전역 초기화 — 모든 워커/서버의 첫 번째 import로 사용

사용법: 각 엔트리포인트(main.py)의 최상단에서 import
    import app.bootstrap  # noqa: F401
"""

from app.config import settings
from app.middleware.logging import setup_logging

setup_logging(settings.app_env)

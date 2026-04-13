import logging
from datetime import datetime, timedelta, timezone

import structlog

KST = timezone(timedelta(hours=9))


class KstFormatter(logging.Formatter):
    """Python 표준 logging용 KST 포매터 — uvicorn 액세스 로그에 적용"""

    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, tz=KST)
        return dt.strftime("[%Y-%m-%d %H:%M:%S]")

    def format(self, record):
        record.kst_time = self.formatTime(record)
        return f"{record.kst_time}[{record.levelname:8s}] {record.getMessage()}"


def _kst_timestamp_prefix(logger, method_name, event_dict):
    """KST 타임스탬프를 [YYYY-MM-DD HH:MM:SS] 형태로 맨 앞에 추가"""
    now_kst = datetime.now(KST)
    event_dict["_kst_prefix"] = now_kst.strftime("[%Y-%m-%d %H:%M:%S]")
    return event_dict


def _prepend_kst_to_output(logger, method_name, event_dict):
    """JSON 렌더링 전에 KST prefix를 추출하여 최종 출력에 붙임"""
    prefix = event_dict.pop("_kst_prefix", "")
    return event_dict, prefix


class KstPrefixRenderer:
    """[KST시간][등급][전략] 이벤트 key=value 형태로 출력"""

    def __call__(self, logger, method_name, event_dict):
        prefix = event_dict.pop("_kst_prefix", "")
        level = event_dict.pop("level", "info")
        event = event_dict.pop("event", "")
        event_dict.pop("timestamp", None)  # JSON 내부 UTC timestamp 제거

        strategy = event_dict.pop("strategy", None)
        strategy_part = f"[{strategy}]" if strategy else ""

        # key=value 형태로 나머지 필드 출력
        parts = []
        for k, v in event_dict.items():
            parts.append(f"{k}={v}")
        detail = " ".join(parts)

        line = f"{prefix}[{level:8s}]{strategy_part} {event}"
        if detail:
            line += f"  {detail}"
        return line


def setup_logging(environment: str = "development") -> None:
    """structlog + 표준 logging 통합 설정 — 모든 로그에 KST 타임스탬프"""
    # 1. structlog 설정
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _kst_timestamp_prefix,
            KstPrefixRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(),
    )

    # 2. Python 표준 logging 설정 (uvicorn 액세스 로그 등)
    kst_formatter = KstFormatter()
    root_handler = logging.StreamHandler()
    root_handler.setFormatter(kst_formatter)

    # uvicorn 로거에 적용
    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.addHandler(root_handler)
        uv_logger.propagate = False

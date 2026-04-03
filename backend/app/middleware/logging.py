from datetime import datetime, timezone, timedelta

import structlog

KST = timezone(timedelta(hours=9))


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
    """KST 타임스탬프를 맨 앞에 붙이는 커스텀 렌더러"""

    def __init__(self):
        self._json = structlog.processors.JSONRenderer(ensure_ascii=False)

    def __call__(self, logger, method_name, event_dict):
        prefix = event_dict.pop("_kst_prefix", "")
        json_str = self._json(logger, method_name, event_dict)
        if prefix:
            return f"{prefix} {json_str}"
        return json_str


def setup_logging(environment: str = "development") -> None:
    """structlog JSON 로깅 설정 — KST 타임스탬프 prefix"""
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

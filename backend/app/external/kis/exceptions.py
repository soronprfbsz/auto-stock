"""한국투자증권 API 전용 예외"""

from app.common.exception import AppException


class KisTokenExpiredError(AppException):
    def __init__(self) -> None:
        super().__init__(401, "KIS_TOKEN_EXPIRED", "한투 API 토큰이 만료되었습니다.")


class KisRateLimitedError(AppException):
    def __init__(self) -> None:
        super().__init__(429, "KIS_RATE_LIMITED", "한투 API 호출 제한을 초과했습니다.")


class KisApiError(AppException):
    def __init__(self, message: str = "한투 API 오류가 발생했습니다.", details: dict | None = None) -> None:
        super().__init__(502, "KIS_API_ERROR", message, details)


class KisAuthError(AppException):
    def __init__(self, message: str = "한투 API 인증에 실패했습니다.") -> None:
        super().__init__(401, "KIS_AUTH_ERROR", message)

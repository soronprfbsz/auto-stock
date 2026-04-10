"""한국투자증권 API 전용 예외

NOTE: common/exception.py에도 동일 클래스가 정의되어 있음.
이 모듈은 kis 패키지 내부에서만 import하며, 클래스 변수 방식으로 통일.
"""

from app.common.exceptions import AppException


class KisTokenExpiredError(AppException):
    status_code = 401
    code = "KIS_TOKEN_EXPIRED"
    message = "한투 API 토큰이 만료되었습니다."


class KisRateLimitedError(AppException):
    status_code = 429
    code = "KIS_RATE_LIMITED"
    message = "한투 API 호출 제한을 초과했습니다."


class KisApiError(AppException):
    status_code = 502
    code = "KIS_API_ERROR"
    message = "한투 API 오류가 발생했습니다."


class KisAuthError(AppException):
    status_code = 401
    code = "KIS_AUTH_ERROR"
    message = "한투 API 인증에 실패했습니다."

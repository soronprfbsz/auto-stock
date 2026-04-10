from typing import Any


class AppException(Exception):
    """애플리케이션 기본 예외 클래스"""

    status_code: int = 500
    code: str = "INTERNAL_ERROR"
    message: str = "서버 내부 오류가 발생했습니다."

    def __init__(self, message: str | None = None, details: Any = None):
        self.message = message or self.__class__.message
        self.details = details
        super().__init__(self.message)

    def to_dict(self) -> dict:
        """에러 응답 형식으로 변환"""
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            }
        }


# 공통 에러
class ValidationError(AppException):
    """입력값 유효성 검증 실패"""

    status_code = 400
    code = "VALIDATION_ERROR"
    message = "입력값이 유효하지 않습니다."


class NotFoundError(AppException):
    """리소스를 찾을 수 없음"""

    status_code = 404
    code = "NOT_FOUND"
    message = "요청한 리소스를 찾을 수 없습니다."


class ConflictError(AppException):
    """리소스 충돌"""

    status_code = 409
    code = "CONFLICT"
    message = "리소스 충돌이 발생했습니다."


# Trade 도메인 에러
class TradeNotFoundError(AppException):
    """거래를 찾을 수 없음"""

    status_code = 404
    code = "TRADE_NOT_FOUND"
    message = "거래를 찾을 수 없습니다."


class TradeInsufficientFundError(AppException):
    """잔고 부족"""

    status_code = 400
    code = "TRADE_INSUFFICIENT_FUND"
    message = "잔고가 부족합니다."


class TradeRiskLimitError(AppException):
    """리스크 한도 초과"""

    status_code = 400
    code = "TRADE_RISK_LIMIT"
    message = "리스크 한도를 초과했습니다."


# Stock 도메인 에러
class StockNotFoundError(AppException):
    """종목을 찾을 수 없음"""

    status_code = 404
    code = "STOCK_NOT_FOUND"
    message = "종목을 찾을 수 없습니다."


class StockAlreadyExistsError(AppException):
    """종목이 이미 존재"""

    status_code = 409
    code = "STOCK_ALREADY_EXISTS"
    message = "이미 등록된 종목입니다."


# KIS API 에러
class KisTokenExpiredError(AppException):
    """KIS 토큰 만료"""

    status_code = 401
    code = "KIS_TOKEN_EXPIRED"
    message = "KIS API 토큰이 만료되었습니다."


class KisRateLimitedError(AppException):
    """KIS API 호출 제한"""

    status_code = 429
    code = "KIS_RATE_LIMITED"
    message = "KIS API 호출 한도를 초과했습니다."


class KisApiError(AppException):
    """KIS API 일반 오류"""

    status_code = 502
    code = "KIS_API_ERROR"
    message = "KIS API 호출 중 오류가 발생했습니다."


# AI 에러
class AiProviderError(AppException):
    """AI 제공자 오류"""

    status_code = 502
    code = "AI_PROVIDER_ERROR"
    message = "AI 제공자 호출 중 오류가 발생했습니다."


class AiTimeoutError(AppException):
    """AI 응답 타임아웃"""

    status_code = 504
    code = "AI_TIMEOUT"
    message = "AI 응답 시간이 초과되었습니다."

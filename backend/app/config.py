from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """애플리케이션 설정 (환경변수에서 로드)"""

    # App
    app_env: str = "development"

    # Database
    database_url: str = "postgresql+asyncpg://auto_stock:changeme@localhost:5432/auto_stock"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # KIS API (실전)
    kis_app_key: str = ""
    kis_app_secret: str = ""
    kis_account_no: str = ""
    kis_is_real: bool = False  # deprecated: Redis 기반 동적 모드로 대체

    # KIS API (모의투자)
    kis_mock_app_key: str = ""
    kis_mock_app_secret: str = ""
    kis_mock_account_no: str = ""

    # 거래 모드 기본값 ("real" | "mock")
    kis_default_mode: str = "mock"

    # AI Provider
    ai_provider: str = "claude"
    ai_api_key: str = ""
    ai_model: str = "claude-haiku-4-5-20251001"

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # 초기 투자 자금 (모드별)
    mock_initial_capital: int = 30_000_000
    real_initial_capital: int = 0  # 실전은 KIS 예수금 기반, 0이면 KIS net_asset 사용

    # DART Open API
    dart_api_key: str = ""
    dart_polling_interval_sec: int = 120

    # Screener
    screener_enabled: bool = True
    screener_polling_interval_sec: int = 300

    model_config = {"env_file": ".env"}


settings = Settings()

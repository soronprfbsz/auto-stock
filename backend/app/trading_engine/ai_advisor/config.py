"""AI Advisor 프로바이더 팩토리"""

from app.config import settings
from app.trading_engine.ai_advisor.base import AiAdvisorBase
from app.trading_engine.ai_advisor.claude_advisor import ClaudeAdvisor
from app.trading_engine.ai_advisor.gemini_advisor import GeminiAdvisor
from app.trading_engine.ai_advisor.openai_advisor import OpenAiAdvisor


def create_ai_advisor() -> AiAdvisorBase:
    """환경변수 기반 AI Advisor 생성"""
    if settings.ai_provider == "openai":
        return OpenAiAdvisor(api_key=settings.ai_api_key, model=settings.ai_model)
    if settings.ai_provider == "gemini":
        return GeminiAdvisor(api_key=settings.ai_api_key, model=settings.ai_model)
    return ClaudeAdvisor(api_key=settings.ai_api_key, model=settings.ai_model)

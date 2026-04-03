"""AI Advisor 프로바이더 팩토리"""

from app.config import settings
from app.worker.trading.ai_advisor.base import AiAdvisorBase
from app.worker.trading.ai_advisor.claude_advisor import ClaudeAdvisor
from app.worker.trading.ai_advisor.gemini_advisor import GeminiAdvisor
from app.worker.trading.ai_advisor.openai_advisor import OpenAiAdvisor


def create_ai_advisor(strategy_type: str = "scalping", custom_prompt: str | None = None) -> AiAdvisorBase:
    """환경변수 기반 AI Advisor 생성. custom_prompt가 있으면 우선 사용."""
    if settings.ai_provider == "openai":
        return OpenAiAdvisor(api_key=settings.ai_api_key, model=settings.ai_model, strategy_type=strategy_type, custom_prompt=custom_prompt)
    if settings.ai_provider == "gemini":
        return GeminiAdvisor(api_key=settings.ai_api_key, model=settings.ai_model, strategy_type=strategy_type, custom_prompt=custom_prompt)
    return ClaudeAdvisor(api_key=settings.ai_api_key, model=settings.ai_model, strategy_type=strategy_type, custom_prompt=custom_prompt)

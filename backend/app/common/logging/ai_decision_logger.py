"""AI 판단 결과를 ai_decision 테이블에 저장하는 공통 유틸리티

모든 전략에서 AI를 호출한 후 이 함수로 결과를 기록한다.
"""

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.ai_log.models import AiDecision


async def save_ai_decision(
    db: AsyncSession,
    *,
    stock_code: str,
    decision: str,
    confidence: float,
    reasoning: str,
    strategy_type: str,
    trading_mode: str = "mock",
    indicators: dict | None = None,
    prompt_text: str = "",
    provider: str = "",
    model: str = "",
    token_input: int = 0,
    token_output: int = 0,
    cost_usd: float = 0.0,
) -> AiDecision:
    """AI 판단 결과를 ai_decision에 저장하고 객체를 반환한다."""
    record = AiDecision(
        stock_code=stock_code,
        decision=decision,
        confidence=confidence,
        indicator_snapshot=indicators or {},
        prompt_text=prompt_text[:2000] if prompt_text else "",
        response_text=reasoning[:2000] if reasoning else "",
        provider=provider,
        model=model,
        token_usage_input=token_input,
        token_usage_output=token_output,
        cost_usd=cost_usd,
        strategy_type=strategy_type,
        trading_mode=trading_mode,
        decided_at=datetime.now(timezone.utc),
    )
    db.add(record)
    await db.flush()  # id 생성을 위해 flush (commit은 호출자)
    return record

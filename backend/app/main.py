from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.ai_log.router import router as ai_log_router
from app.api.dashboard.router import router as dashboard_router
from app.api.disclosure.router import router as disclosure_router
from app.api.portfolio.router import router as portfolio_router
from app.api.scan_detail.router import router as scan_detail_router
from app.api.scan_log.router import router as scan_log_router
from app.api.screener.router import router as screener_router
from app.api.setting.router import router as setting_router
from app.api.stock.router import router as stock_router
from app.api.system.router import router as system_router
from app.api.system.ws_router import router as ws_router
from app.api.trade.router import router as trade_router
from app.common.database import async_session_factory
from app.common.exception import AppException
from app.common.seeds import seed_strategy_configs
from app.config import settings
from app.middleware.error_handler import app_exception_handler, generic_exception_handler, validation_exception_handler
from app.middleware.logging import setup_logging
from app.middleware.request_id import RequestIdMiddleware

# API 서버도 import 시점에 KST 로깅 적용
setup_logging(settings.app_env)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with async_session_factory() as db:
        await seed_strategy_configs(db)
    yield


app = FastAPI(title="Auto Stock API", lifespan=lifespan)

# Middleware
app.add_middleware(RequestIdMiddleware)

# Exception Handlers
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# Routers
app.include_router(system_router, prefix="/api/systems", tags=["system"])
app.include_router(dashboard_router, prefix="/api/dashboards", tags=["dashboard"])
app.include_router(stock_router, prefix="/api/stocks", tags=["stock"])
app.include_router(trade_router, prefix="/api/trades", tags=["trade"])
app.include_router(portfolio_router, prefix="/api/portfolios", tags=["portfolio"])
app.include_router(ai_log_router, prefix="/api/ai-logs", tags=["ai-log"])
app.include_router(disclosure_router, prefix="/api/disclosures", tags=["disclosure"])
app.include_router(scan_detail_router, prefix="/api/scan-details", tags=["scan-detail"])
app.include_router(scan_log_router, prefix="/api/scan-logs", tags=["scan-log"])
app.include_router(screener_router, prefix="/api/screener", tags=["screener"])
app.include_router(setting_router, prefix="/api/settings", tags=["setting"])
app.include_router(ws_router, prefix="/api", tags=["websocket"])

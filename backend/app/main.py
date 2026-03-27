from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.config import settings
from app.middleware.error_handler import generic_exception_handler, validation_exception_handler
from app.middleware.logging import setup_logging
from app.middleware.request_id import RequestIdMiddleware
from app.system.router import router as system_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.app_env)
    yield


app = FastAPI(title="Stock Automation API", lifespan=lifespan)

# Middleware
app.add_middleware(RequestIdMiddleware)

# Exception Handlers
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# Routers
app.include_router(system_router, prefix="/api/systems", tags=["system"])

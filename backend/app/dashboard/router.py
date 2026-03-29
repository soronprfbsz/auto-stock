from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dependency import get_db
from app.dashboard.schema import DashboardSummaryResponse, EngineStatusResponse
from app.dashboard.service import DashboardService

router = APIRouter()


@router.get("/summary", response_model=DashboardSummaryResponse)
async def get_summary(db: AsyncSession = Depends(get_db)):
    service = DashboardService(db)
    return DashboardSummaryResponse(**(await service.get_summary()))


@router.get("/status", response_model=EngineStatusResponse)
async def get_status(db: AsyncSession = Depends(get_db)):
    service = DashboardService(db)
    return EngineStatusResponse(**(await service.get_engine_status()))

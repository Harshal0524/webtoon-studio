from fastapi import APIRouter

from app.services.gpu_scheduler import gpu_scheduler


router = APIRouter(
    prefix="/api/gpu",
    tags=["GPU"],
)


@router.get("/status")
async def gpu_status():

    return await gpu_scheduler.status()
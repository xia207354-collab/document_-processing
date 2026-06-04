from fastapi import APIRouter
from .api.router import (
    v1 as multi_source_data_handler_router,
)

router = APIRouter()

router.include_router(
    multi_source_data_handler_router,
    prefix="/api/v1/multi_source_data_handler",
    tags=["多源数据处理"],
)

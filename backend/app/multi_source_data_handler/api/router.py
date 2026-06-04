from fastapi import APIRouter

from .v1.data_handler import router as data_handler_router
from .v1.user_api import router as user_api_router


v1 = APIRouter()

v1.include_router(
    data_handler_router,
    prefix="/data_handler",
    tags=["高级用户模式"],
)

v1.include_router(
    user_api_router,
    prefix="/user",
    tags=["普通用户模式"],
)

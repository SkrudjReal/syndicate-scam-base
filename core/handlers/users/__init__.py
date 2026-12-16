from aiogram import Router
from .status import router as status_router
from .get_id import router as get_id_router
from .bot_pm import router as bot_pm_router
from .dev import router as dev_router

users_router = Router()

users_router.include_routers(
    dev_router,
    status_router,
    get_id_router,
    bot_pm_router
)

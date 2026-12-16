from aiogram import Router

from core.filters.is_not_forward import IsNotForwardFilter

from .addions import router as admin_router
from .ai_check import router as ai_check_router
from .admin_staffs import router as admin_staffs_router
from .partnerships import router as partnerships_router
from .help_staff import router_collect_msg, router_collect_msg1
from .help_staff import router as help_staff_router
from .scam_reports_listener import router as scam_reports_listener_router

admi_router = Router()

admi_router.include_routers(
    ai_check_router,
    admin_router,
    admin_staffs_router,
    partnerships_router,
    router_collect_msg,
    help_staff_router,
    router_collect_msg1,
    scam_reports_listener_router,
)

admi_router.message.filter(IsNotForwardFilter())

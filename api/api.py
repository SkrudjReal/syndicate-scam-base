"""
Автономный API-процесс, только запросы к БД. Запуск: python3 -m api

Читает MySQL-креды из settings.env в корне проекта, поднимает
asyncmy pool. Никакой Telegram-логики (pyrogram/kurigram) тут нет —
эндпоинт просто отдаёт значения из таблиц как есть.
"""

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from asyncmy import create_pool
from asyncmy.cursors import DictCursor
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel

from core.utils.db_api.repo_users import RequestsRepoUser


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / "settings.env")

MYSQL_HOST = os.getenv("ip")
MYSQL_DB = os.getenv("db")
MYSQL_USER = os.getenv("user")
MYSQL_PASSWORD = os.getenv("password")

API_KEY = os.getenv("API_KEY")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not API_KEY:
        raise RuntimeError("API_KEY не задан в settings.env — без него API не должно стартовать")

    pool = await create_pool(
        host=MYSQL_HOST,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        db=MYSQL_DB,
        autocommit=True,
    )
    app.state.pool = pool

    yield

    pool.close()
    await pool.wait_closed()


app = FastAPI(title="Syndicate Scam Base API", lifespan=lifespan)


async def verify_api_key(x_api_key: Optional[str] = Header(default=None)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


async def get_repo_users(request: Request):
    async with request.app.state.pool.acquire() as conn:
        cur = conn.cursor(cursor=DictCursor)
        try:
            yield RequestsRepoUser(cur=cur)
        finally:
            # Reset the connection before it goes back to the pool. This is
            # harmless with autocommit enabled and protects against a future
            # query accidentally leaving an open transaction behind.
            await conn.rollback()


class ScamCheckResponse(BaseModel):
    id: int
    full_name: str
    username: Optional[str] = None
    status: str
    is_admin: bool
    reason: Optional[str] = None
    proofs: Optional[str] = None
    proofs_reserve: Optional[str] = None
    admin_id: Optional[int] = None
    staff_custom_text: Optional[str] = None


class ScamCheckErrorResponse(BaseModel):
    detail: str


def _normalize_link(link: str) -> str | int:
    stripped = link.strip().removeprefix("@").strip()
    if re.fullmatch(r"-?[0-9]+", stripped):
        value = int(stripped)
        if not -(2**63) <= value < 2**63:
            raise HTTPException(status_code=422, detail="ID is out of range")
        return value
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", stripped):
        raise HTTPException(status_code=422, detail="Expected numeric ID or Telegram username")
    return stripped.lower()


@app.get(
    "/api/scam/check",
    response_model=ScamCheckResponse,
    responses={404: {"model": ScamCheckErrorResponse}, 401: {"model": ScamCheckErrorResponse}},
    summary="Проверить юзера по скам-базе (только БД, без Telegram API)",
)
async def check_scam_api(
    link: Optional[str] = Query(None, description="ID, username или @username"),
    user_id: Optional[str] = Query(None, description="Альтернатива link: ID, username или @username"),
    repo_users=Depends(get_repo_users),
    _auth=Depends(verify_api_key),
):
    if link is None and user_id is None:
        raise HTTPException(status_code=422, detail="Provide link or user_id")
    normalized = _normalize_link(link if link is not None else user_id)
    if link is not None and user_id is not None and normalized != _normalize_link(user_id):
        raise HTTPException(status_code=422, detail="link and user_id must identify the same target")

    user = await repo_users.get_user(normalized)
    if not user:
        raise HTTPException(status_code=404, detail="User not found in database")

    user_id = user["id"]

    check_status = await repo_users.get_check_status(user_id) or {}
    admin_row = await repo_users.get_scamdb_admin(user_id)
    staff_profile = await repo_users.get_admin_staff(user_id)

    status = "clean"
    reason = proofs = proofs_reserve = None
    admin_id = None

    if check_status.get("scam_id"):
        status = "scam"
        reason = check_status.get("scam_reason")
        proofs = check_status.get("scam_proofs")
        proofs_reserve = check_status.get("scam_proofs_reserve")
        admin_id = check_status.get("scam_admin")
    elif check_status.get("scam_partnership_user_id"):
        status = "scam_partnership"
        reason = check_status.get("scam_partnership_reason")
        proofs = check_status.get("scam_partnership_proofs")
        admin_id = check_status.get("scam_partnership_admin")
    elif check_status.get("suspicious_user_id"):
        status = "suspicious"
        reason = check_status.get("suspicious_reason")
        proofs = check_status.get("suspicious_proofs")
        admin_id = check_status.get("suspicious_admin")
    elif check_status.get("partnership_user_id"):
        status = "partner"
    elif check_status.get("exclusion_user_id"):
        status = "exclusion"

    return ScamCheckResponse(
        id=user_id,
        full_name=user.get("full_name"),
        username=user.get("username"),
        status=status,
        is_admin=bool(admin_row and admin_row.get("is_admin")),
        reason=reason,
        proofs=proofs,
        proofs_reserve=proofs_reserve,
        admin_id=admin_id,
        staff_custom_text=staff_profile.get("custom_text") if staff_profile else None,
    )

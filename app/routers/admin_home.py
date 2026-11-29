from fastapi import Request
from fastapi.responses import HTMLResponse

from app.dependencies.auth import AdminDep
from app.dependencies.session import SessionDep
from . import router
from .housing_ui import render_admin


@router.get("/admin", response_class=HTMLResponse)
async def admin_home_view(
    request: Request,
    user: AdminDep,
    db: SessionDep,
    status: str = "",
):
    return render_admin(request, user, status_filter=status)

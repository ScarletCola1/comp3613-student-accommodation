from fastapi import Request
from fastapi.responses import HTMLResponse

from app.dependencies.auth import AuthDep
from app.dependencies.session import SessionDep
from . import router
from .housing_ui import render_home


@router.get("/app", response_class=HTMLResponse)
async def user_home_view(
    request: Request,
    user: AuthDep,
    db: SessionDep,
    area: str = "",
    max_price: str = "",
    amenity: str = "",
):
    return render_home(request, user, area=area, max_price=max_price, amenity=amenity)

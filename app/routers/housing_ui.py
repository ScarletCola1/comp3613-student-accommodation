"""Browser pages for the housing MVP (students, landlords, admin).

Every page calls the same service functions as the JSON API, so the UI
and the API can never disagree about the rules.
"""

from __future__ import annotations

from fastapi import Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.dependencies.auth import AdminDep, AuthDep
from app.services import listings as svc
from app.services.lifecycle import STATES
from app.utilities.flash import flash
from . import router, template_env, templates

ALLOWED_AREAS = {"st_augustine": "St. Augustine", "mount_hope": "Mount Hope"}
ADMIN_STATUSES = list(STATES)

# Actions each role may press (the service re-checks all rules)
LANDLORD_ACTIONS = svc.OWNER_OR_ADMIN
ADMIN_ACTIONS = svc.ADMIN_ONLY
ACTION_LABELS = {
    "submit": "Submit for review",
    "withdraw": "Withdraw",
    "activate": "Activate",
    "deactivate": "Deactivate",
    "resubmit": "Resubmit",
    "verify": "Verify",
    "reject": "Reject",
    "force_deactivate": "Force deactivate",
    "restore": "Restore",
}


def _unread_count(user_id: int) -> int:
    result = svc.get_notifications(user_id)
    if not result.get("ok"):
        return 0
    return sum(1 for n in result["notifications"] if not n["is_read"])


template_env.globals["unread_count"] = _unread_count
template_env.globals["area_label"] = lambda a: ALLOWED_AREAS.get(a, a)
template_env.globals["action_label"] = lambda a: ACTION_LABELS.get(a, a)


def _actions_for(listing: dict, role: str) -> list[str]:
    """Buttons to show for a listing, based on its state and the user's role."""
    allowed = STATES[listing["status"]].allowed_actions()
    wanted = ADMIN_ACTIONS if role == "admin" else LANDLORD_ACTIONS
    return [a for a in allowed if a in wanted and a != "request_review"]


def _go(request: Request, path: str) -> RedirectResponse:
    return RedirectResponse(url=path, status_code=status.HTTP_303_SEE_OTHER)


def _home_for(user) -> str:
    return "/admin" if user.role == "admin" else "/app"


def _listing_view(listing: dict, role: str) -> dict:
    item = dict(listing)
    item["actions"] = _actions_for(listing, role)
    item["amenity_list"] = [
        a.strip() for a in (listing.get("amenities") or "").split(",") if a.strip()
    ]
    return item


# --- Student + landlord home -------------------------------------------------

def render_home(request: Request, user, area: str = "", max_price: str = "", amenity: str = ""):
    if user.role == "admin":
        return _go(request, "/admin")

    if user.role == "student":
        price = int(max_price) if max_price.strip().isdigit() else None
        result = svc.browse_for_students(
            user.id, area=area or None, max_price=price, amenity=amenity or None
        )
        return templates.TemplateResponse(
            request=request,
            name="student_home.html",
            context={
                "user": user,
                "ok": result.get("ok"),
                "error": result.get("error"),
                "listings": [_listing_view(i, "student") for i in result.get("listings", [])],
                "filters": {"area": area, "max_price": max_price, "amenity": amenity},
                "areas": ALLOWED_AREAS,
            },
        )

    if user.role == "landlord":
        mine = [
            _listing_view(i, "landlord")
            for i in svc.list_all()
            if i["landlord_id"] == user.id
        ]
        return templates.TemplateResponse(
            request=request,
            name="landlord_home.html",
            context={"user": user, "listings": mine},
        )

    return templates.TemplateResponse(
        request=request, name="app.html", context={"user": user}
    )


# --- Student: messaging ------------------------------------------------------

@router.post("/app/messages")
async def send_message(
    request: Request,
    user: AuthDep,
    listing_id: int = Form(),
    body: str = Form(),
):
    result = svc.send_message(user.id, listing_id, body)
    if result.get("ok"):
        flash(request, "Message sent to the landlord.", "success")
    else:
        flash(request, result.get("error", "Could not send message"), "danger")
    return _go(request, "/app")


# --- Landlord: create, edit, lifecycle, history, inbox -----------------------

@router.get("/app/listings/new", response_class=HTMLResponse)
async def new_listing_view(request: Request, user: AuthDep):
    return templates.TemplateResponse(
        request=request,
        name="listing_form.html",
        context={"user": user, "listing": None, "areas": ALLOWED_AREAS},
    )


@router.post("/app/listings/new")
async def new_listing_action(
    request: Request,
    user: AuthDep,
    title: str = Form(""),
    area: str = Form(""),
    price: str = Form("0"),
    amenities: str = Form(""),
    contact_phone: str = Form(""),
    contact_email: str = Form(""),
    photos: str = Form(""),
    intent: str = Form("submit"),
):
    result = svc.submit_listing(
        user.id,
        title=title,
        area=area,
        price=int(price) if price.strip().lstrip("-").isdigit() else 0,
        amenities=amenities,
        contact_phone=contact_phone,
        contact_email=contact_email,
        photos=photos,
        save_as_draft=(intent == "draft"),
    )
    if not result.get("ok"):
        flash(request, result.get("error", "Could not save listing"), "danger")
        return templates.TemplateResponse(
            request=request,
            name="listing_form.html",
            status_code=400,
            context={
                "user": user,
                "areas": ALLOWED_AREAS,
                "listing": {
                    "title": title, "area": area, "price": price,
                    "amenities": amenities, "contact_phone": contact_phone,
                    "contact_email": contact_email, "photos": photos,
                },
            },
        )
    flash(
        request,
        "Draft saved." if intent == "draft" else "Listing submitted for admin verification.",
        "success",
    )
    return _go(request, "/app")


@router.get("/app/listings/{listing_id}/edit", response_class=HTMLResponse)
async def edit_listing_view(request: Request, listing_id: int, user: AuthDep):
    listing = next((i for i in svc.list_all() if i["id"] == listing_id), None)
    if listing is None or (user.role == "landlord" and listing["landlord_id"] != user.id):
        flash(request, "Listing not found.", "danger")
        return _go(request, _home_for(user))
    return templates.TemplateResponse(
        request=request,
        name="listing_form.html",
        context={"user": user, "listing": listing, "areas": ALLOWED_AREAS},
    )


@router.post("/app/listings/{listing_id}/edit")
async def edit_listing_action(
    request: Request,
    listing_id: int,
    user: AuthDep,
    title: str = Form(""),
    area: str = Form(""),
    price: str = Form("0"),
    amenities: str = Form(""),
    contact_phone: str = Form(""),
    contact_email: str = Form(""),
    photos: str = Form(""),
):
    changes = {
        "title": title, "area": area,
        "price": int(price) if price.strip().lstrip("-").isdigit() else 0,
        "amenities": amenities, "contact_phone": contact_phone,
        "contact_email": contact_email, "photos": photos,
    }
    result = svc.edit_listing(user.id, listing_id, changes)
    if not result.get("ok"):
        flash(request, result.get("error", "Could not save changes"), "danger")
        return _go(request, f"/app/listings/{listing_id}/edit")
    new_status = result["listing"]["status"]
    if new_status == "re_review":
        flash(request, "Changes saved. Price, area or amenities changed, so the admin must re-verify this listing.", "warning")
    else:
        flash(request, "Changes saved.", "success")
    return _go(request, _home_for(user))


@router.post("/app/listings/{listing_id}/transition")
async def transition_action(
    request: Request,
    listing_id: int,
    user: AuthDep,
    action: str = Form(),
    reason: str = Form(""),
):
    result = svc.transition(user.id, listing_id, action, reason)
    if result.get("ok"):
        flash(
            request,
            f"{ACTION_LABELS.get(action, action)} done. Listing is now {result['listing']['status'].replace('_', ' ')}.",
            "success",
        )
    else:
        flash(request, result.get("error", "Action failed"), "danger")
    return _go(request, _home_for(user))


@router.get("/app/listings/{listing_id}/history", response_class=HTMLResponse)
async def history_view(request: Request, listing_id: int, user: AuthDep):
    result = svc.get_history(user.id, listing_id)
    if not result.get("ok"):
        flash(request, result.get("error", "History not available"), "danger")
        return _go(request, _home_for(user))
    listing = next((i for i in svc.list_all() if i["id"] == listing_id), None)
    return templates.TemplateResponse(
        request=request,
        name="history.html",
        context={"user": user, "listing": listing, "history": result["history"]},
    )


@router.get("/app/inbox", response_class=HTMLResponse)
async def inbox_view(request: Request, user: AuthDep):
    result = svc.landlord_inbox(user.id)
    if not result.get("ok"):
        flash(request, result.get("error", "Inbox not available"), "danger")
        return _go(request, _home_for(user))
    return templates.TemplateResponse(
        request=request,
        name="inbox.html",
        context={"user": user, "messages": result["messages"]},
    )


# --- Notifications (all roles) -------------------------------------------------

@router.get("/app/notifications", response_class=HTMLResponse)
async def notifications_view(request: Request, user: AuthDep):
    result = svc.get_notifications(user.id)
    return templates.TemplateResponse(
        request=request,
        name="notifications.html",
        context={"user": user, "notifications": result.get("notifications", [])},
    )


@router.post("/app/notifications/{notification_id}/read")
async def read_notification_action(request: Request, notification_id: int, user: AuthDep):
    svc.mark_notification_read(user.id, notification_id)
    return _go(request, "/app/notifications")


# --- Admin dashboard -------------------------------------------------------------

def render_admin(request: Request, user, status_filter: str = ""):
    items = svc.list_all(status=status_filter or None)
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "user": user,
            "listings": [_listing_view(i, "admin") for i in items],
            "statuses": ADMIN_STATUSES,
            "status_filter": status_filter,
        },
    )

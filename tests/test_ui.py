"""Browser-page tests: each role logs in through the real login form and
walks the listing lifecycle using only the HTML pages (no API calls)."""

import re

from fastapi.testclient import TestClient

from app.main import app
from app.seed import seed


def setup_module() -> None:
    seed(reset=True)


def _client(username: str, password: str) -> TestClient:
    c = TestClient(app, follow_redirects=True)
    r = c.post("/login", data={"username": username, "password": password})
    assert r.status_code == 200
    return c


def _newest_listing_id(admin: TestClient, title: str) -> int:
    html = admin.get("/admin").text
    row = re.search(r"<tr>\s*<td>(\d+)</td>\s*<td>%s</td>" % re.escape(title), html)
    assert row, "listing not on admin page"
    return int(row.group(1))


FORM = {
    "title": "UI Test Room",
    "area": "st_augustine",
    "price": "1800",
    "amenities": "wifi, parking",
    "contact_phone": "555-0100",
    "contact_email": "ui@example.com",
    "intent": "submit",
}


def test_pages_require_login():
    anon = TestClient(app, follow_redirects=False)
    for path in ["/app", "/admin", "/app/inbox", "/app/notifications", "/app/listings/new"]:
        assert "Return to sign in" in anon.get(path).text


def test_student_sees_only_active_listings_and_can_filter():
    student = _client("student", "stud-dev")
    page = student.get("/app")
    assert page.status_code == 200
    assert "Find housing" in page.text
    # nothing pending or draft is shown to students
    assert "badge" not in page.text.split("Find housing", 1)[1].split("<form")[0]
    filtered = student.get("/app", params={"area": "mount_hope", "max_price": "1"})
    assert "No listings match" in filtered.text


def test_full_lifecycle_through_the_ui():
    landlord = _client("landlord", "land-dev")
    admin = _client("admin", "admin-dev")
    student = _client("student", "stud-dev")

    # Landlord creates a listing
    r = landlord.post("/app/listings/new", data=FORM)
    assert r.status_code == 200
    assert "Listing submitted for admin verification" in r.text
    assert "UI Test Room" in r.text
    lid = _newest_listing_id(admin, "UI Test Room")

    # Admin is notified, then verifies
    assert "waiting for verification" in admin.get("/app/notifications").text
    r = admin.post(f"/app/listings/{lid}/transition", data={"action": "verify"})
    assert "verified" in r.text

    # Not visible to students until the landlord activates it
    assert "UI Test Room" not in student.get("/app").text
    r = landlord.post(f"/app/listings/{lid}/transition", data={"action": "activate"})
    assert "active" in r.text
    assert "UI Test Room" in student.get("/app").text

    # Student messages the landlord, who sees it in the inbox
    r = student.post("/app/messages", data={"listing_id": lid, "body": "Is it still free?"})
    assert "Message sent" in r.text
    assert "Is it still free?" in landlord.get("/app/inbox").text

    # A significant edit sends the listing back to re-review and hides it
    r = landlord.post(
        f"/app/listings/{lid}/edit", data={**FORM, "price": "2100"}
    )
    assert "re-verify" in r.text
    assert "UI Test Room" not in student.get("/app").text

    # Admin re-verifies, then force-deactivates (reason required)
    admin.post(f"/app/listings/{lid}/transition", data={"action": "verify"})
    assert "UI Test Room" in student.get("/app").text
    r = admin.post(
        f"/app/listings/{lid}/transition",
        data={"action": "force_deactivate", "reason": ""},
    )
    assert "reason is required" in r.text
    r = admin.post(
        f"/app/listings/{lid}/transition",
        data={"action": "force_deactivate", "reason": "Reported as unsafe"},
    )
    assert "force deactivated" in r.text
    assert "UI Test Room" not in student.get("/app").text

    # History shows every change with the reason
    history = admin.get(f"/app/listings/{lid}/history").text
    assert "Reported as unsafe" in history
    assert "verify" in history.lower()
    # The landlord got a notification about the admin's action
    assert "Reported as unsafe" in landlord.get("/app/notifications").text


def test_reject_needs_reason_and_landlord_can_resubmit():
    landlord = _client("landlord", "land-dev")
    admin = _client("admin", "admin-dev")
    landlord.post("/app/listings/new", data={**FORM, "title": "Reject Me Room"})
    lid = _newest_listing_id(admin, "Reject Me Room")
    r = admin.post(f"/app/listings/{lid}/transition", data={"action": "reject", "reason": " "})
    assert "reason is required" in r.text
    r = admin.post(
        f"/app/listings/{lid}/transition",
        data={"action": "reject", "reason": "Photos missing"},
    )
    assert "rejected" in r.text
    r = landlord.post(f"/app/listings/{lid}/transition", data={"action": "resubmit"})
    assert "pending" in r.text


def test_bad_input_and_role_gates():
    landlord = _client("landlord", "land-dev")
    other = _client("landlord2", "land-dev")
    student = _client("student", "stud-dev")

    r = landlord.post("/app/listings/new", data={**FORM, "area": "port_of_spain"})
    assert "area must be" in r.text
    r = landlord.post("/app/listings/new", data={**FORM, "amenities": " "})
    assert "amenity" in r.text

    landlord.post("/app/listings/new", data={**FORM, "title": "Draft Room", "intent": "draft"})
    admin = _client("admin", "admin-dev")
    lid = _newest_listing_id(admin, "Draft Room")
    # another landlord cannot act on or view it
    assert "not your listing" in other.post(
        f"/app/listings/{lid}/transition", data={"action": "submit"}
    ).text
    assert "not your listing" in other.get(f"/app/listings/{lid}/history").text
    # a student cannot use the admin dashboard or landlord pages
    assert "Return to sign in" in student.get("/admin").text
    assert "landlords only" in student.get("/app/inbox").text


def test_notifications_can_be_marked_read():
    landlord = _client("landlord", "land-dev")
    admin = _client("admin", "admin-dev")
    landlord.post("/app/listings/new", data={**FORM, "title": "Notify Room"})
    page = admin.get("/app/notifications").text
    nid = re.search(r"/app/notifications/(\d+)/read", page).group(1)
    after = admin.post(f"/app/notifications/{nid}/read").text
    assert f"/app/notifications/{nid}/read" not in after

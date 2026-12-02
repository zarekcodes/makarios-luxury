"""Inquiries in the admin (#33): the owners' inbox, its status filter, and what they may change."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.admin import local_time
from app.models import Inquiry, InquiryStatus, Watch
from app.services import admin_accounts
from tests.test_admin import PASSWORD, FakeClock, admin_client, edit_form, log_in


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def session_maker(engine: Engine) -> Callable[[], Session]:
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def owner(session: Session) -> str:
    admin_accounts.set_password(session, "owner", PASSWORD)
    return "owner"


@pytest.fixture
def client(session_maker: Callable[[], Session], clock: FakeClock) -> TestClient:
    return admin_client(session_maker, clock)


@pytest.fixture
def inquiries(session: Session) -> list[Inquiry]:
    """Three inquiries about a seeded watch: an old closed one, a contacted one, and a new one."""
    watch = session.query(Watch).order_by(Watch.id).first()
    made = [
        Inquiry(
            watch=watch,
            watch_label="Aurelian Meridian Chronograph, ref. AM-1",
            name="Old Buyer",
            email="old@example.com",
            status=InquiryStatus.CLOSED,
            received_at=datetime(2026, 11, 20, 15, 0, tzinfo=UTC),
        ),
        Inquiry(
            watch=watch,
            watch_label="Aurelian Meridian Chronograph, ref. AM-1",
            name="Phone Buyer",
            phone="214-555-0100",
            offer=8000,
            status=InquiryStatus.CONTACTED,
            received_at=datetime(2026, 11, 28, 15, 0, tzinfo=UTC),
        ),
        Inquiry(
            watch=watch,
            watch_label="Aurelian Meridian Chronograph, ref. AM-1",
            name="New Buyer",
            email="new@example.com",
            phone="972-555-0199",
            message="Is the bracelet original?",
            received_at=datetime(2026, 12, 1, 20, 5, tzinfo=UTC),
        ),
    ]
    session.add_all(made)
    session.commit()
    return made


@pytest.mark.usefixtures("inquiries")
def test_the_inbox_lists_inquiries_newest_first(client: TestClient, owner: str) -> None:
    log_in(client, owner, PASSWORD)

    html = client.get("/admin/inquiry/list").text

    positions = [html.index(name) for name in ("New Buyer", "Phone Buyer", "Old Buyer")]
    assert positions == sorted(positions)
    assert "new@example.com · 972-555-0199" in html
    assert "$8,000" in html
    assert "Contacted" in html


def test_times_read_in_the_owners_time_zone() -> None:
    """20:05 UTC on Dec 1 is 2:05 PM in Texas."""
    assert local_time(datetime(2026, 12, 1, 20, 5, tzinfo=UTC)) == "Dec 1, 2026, 2:05 PM"


@pytest.mark.usefixtures("inquiries")
def test_the_inbox_filters_by_status(client: TestClient, owner: str) -> None:
    log_in(client, owner, PASSWORD)

    html = client.get("/admin/inquiry/list?status=NEW").text

    assert "New Buyer" in html
    assert "Phone Buyer" not in html
    assert "Old Buyer" not in html


def test_the_inbox_is_behind_the_login(client: TestClient) -> None:
    response = client.get("/admin/inquiry/list", follow_redirects=False)

    assert response.status_code in (302, 303)
    assert "/admin/login" in response.headers["location"]


def test_the_details_page_shows_everything_the_buyer_sent(
    client: TestClient, owner: str, inquiries: list[Inquiry]
) -> None:
    log_in(client, owner, PASSWORD)

    html = client.get(f"/admin/inquiry/details/{inquiries[2].id}").text

    for shown in ("New Buyer", "new@example.com", "972-555-0199", "Is the bracelet original?"):
        assert shown in html


def test_owners_change_only_the_status_and_their_notes(
    client: TestClient, owner: str, inquiries: list[Inquiry]
) -> None:
    """What the buyer sent stays as they sent it."""
    log_in(client, owner, PASSWORD)

    form = edit_form(client.get(f"/admin/inquiry/edit/{inquiries[2].id}").text)

    assert {"status", "notes"} <= form.keys()
    assert not {"name", "email", "phone", "message", "offer", "watch_label"} & form.keys()


def test_an_owner_moves_an_inquiry_along_and_the_audit_log_says_who(
    client: TestClient,
    owner: str,
    inquiries: list[Inquiry],
    session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    inquiry = inquiries[2]
    log_in(client, owner, PASSWORD)
    caplog.set_level(logging.INFO, logger="makarios.admin.audit")

    form = edit_form(client.get(f"/admin/inquiry/edit/{inquiry.id}").text)
    form |= {"status": "CONTACTED", "notes": "Called, sending bracelet photos."}
    response = client.post(f"/admin/inquiry/edit/{inquiry.id}", data=form, follow_redirects=False)

    assert response.status_code == 302
    session.refresh(inquiry)
    assert inquiry.status is InquiryStatus.CONTACTED
    assert inquiry.notes == "Called, sending bracelet photos."
    assert inquiry.name == "New Buyer"
    [entry] = [r.getMessage() for r in caplog.records if "admin update" in r.getMessage()]
    assert "by=owner" in entry


@pytest.mark.usefixtures("inquiries")
def test_owners_cannot_create_or_delete_inquiries(
    client: TestClient, owner: str, session: Session
) -> None:
    log_in(client, owner, PASSWORD)

    assert client.get("/admin/inquiry/create").status_code in (403, 404)
    assert client.delete("/admin/inquiry/delete?pks=1").status_code in (403, 404)
    assert session.query(Inquiry).count() == 3

"""The inquiry form (#31): its rules, its rate limit, and the route that ties them to a page.

The route reads the flag and the rate limit through dependencies, so each test
hands it settings with the flag set and a fresh limit, the same override that
swaps in the test database.
"""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.main import app
from app.models import Inquiry, InquiryStatus, WatchStatus
from app.routes.pages import get_inquiry_limit
from app.services.inquiries import MAX_INQUIRIES, InquiryForm, InquiryLimit
from tests.test_watch_detail_page import add_watch

client = TestClient(app, follow_redirects=False)

SLUG = "halden-tidewater-gmt"
URL = f"/watches/{SLUG}/inquiry"
VALID = {"name": "Dana Reyes", "email": "dana@example.com", "phone": "", "message": "", "offer": ""}


def set_inquiry_flag(monkeypatch: pytest.MonkeyPatch, *, enabled: bool) -> None:
    flagged = Settings(_env_file=None, inquiry_form_enabled=enabled)
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: flagged)


@pytest.fixture(autouse=True)
def fresh_limit(monkeypatch: pytest.MonkeyPatch) -> InquiryLimit:
    """Each test starts with no inquiries counted, so tests can't use up each other's hour."""
    limit = InquiryLimit()
    monkeypatch.setitem(app.dependency_overrides, get_inquiry_limit, lambda: limit)
    return limit


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    set_inquiry_flag(monkeypatch, enabled=True)


@pytest.fixture
def watch(session: Session) -> None:
    add_watch(session, SLUG)


def saved(session: Session) -> list[Inquiry]:
    session.expire_all()
    return list(session.scalars(select(Inquiry)))


def form(**changes: str) -> InquiryForm:
    return InquiryForm.read(VALID | changes)


# The rules


@pytest.mark.parametrize(
    "contact",
    [
        {"email": "dana@example.com", "phone": ""},
        {"email": "", "phone": "+1 (214) 555-0100"},
        {"email": "dana@example.com", "phone": "214.555.0100"},
    ],
)
def test_a_name_and_an_email_or_a_phone_is_enough(contact: dict[str, str]) -> None:
    assert form(**contact).is_valid


def test_neither_an_email_nor_a_phone_is_refused() -> None:
    checked = form(email="", phone="")

    assert set(checked.errors) == {"contact"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("name", "x" * 121),
        ("email", "dana.example.com"),
        ("email", "dana@example"),
        ("email", "dana @example.com"),
        ("phone", "call me"),
        ("phone", "555-01"),
        ("phone", "1" * 16),
        ("message", "x" * 2001),
        ("offer", "abc"),
        ("offer", "0"),
        ("offer", "-500"),
        ("offer", "8500.50"),
        ("offer", "10000001"),
    ],
)
def test_each_rule_names_the_field_it_is_about(field: str, value: str) -> None:
    checked = form(**{field: value})

    assert field in checked.errors
    assert not checked.is_valid


@pytest.mark.parametrize("field", ["name", "email", "phone", "offer"])
def test_a_line_break_in_a_one_line_field_is_refused(field: str) -> None:
    """In the owners' notification email (#32), a line break could start a forged header."""
    value = {"name": "Dana", "email": "dana@example.com", "phone": "2145550100", "offer": "8500"}
    checked = form(**{field: value[field] + "\r\nBcc: everyone@example.com"})

    assert checked.errors[field] == "Please keep this to one line."


@pytest.mark.parametrize(("typed", "dollars"), [("8500", 8500), ("$8,500", 8500), ("", None)])
def test_an_offer_reads_the_way_people_type_it(typed: str, dollars: int | None) -> None:
    assert form(offer=typed).offer_dollars == dollars


def test_values_are_trimmed_and_kept_even_when_wrong() -> None:
    """So the page can show the form again as the buyer left it."""
    checked = form(name="  Dana  ", email="  not-an-email ")

    assert checked.name == "Dana"
    assert checked.email == "not-an-email"
    assert "email" in checked.errors


def test_the_honeypot_marks_a_bot() -> None:
    assert InquiryForm.read(VALID | {"website": "https://spam.example"}).is_spam
    assert not form().is_spam


# The rate limit


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_limit_refuses_past_its_count_and_forgets_after_the_hour() -> None:
    clock = FakeClock()
    limit = InquiryLimit(clock=clock)

    assert all(limit.allow("203.0.113.9") for _ in range(MAX_INQUIRIES))
    assert not limit.allow("203.0.113.9")
    assert limit.allow("198.51.100.4"), "another address has its own count"

    clock.now += 60 * 60 + 1
    assert limit.allow("203.0.113.9")


def test_the_limit_holds_when_inquiries_arrive_at_the_same_moment() -> None:
    """The route runs on a thread pool, so the check and the count must be one step.

    Fifty threads wait at a barrier and then all ask at once. Exactly
    MAX_INQUIRIES may get through. The clock sleeps a moment on every read,
    which holds open the gap between checking and counting that a real race
    falls into; without the lock, about four times the limit gets through.
    """

    def slow_clock() -> float:
        time.sleep(0.001)
        return time.monotonic()

    limit = InquiryLimit(clock=slow_clock)
    barrier = threading.Barrier(50)
    allowed: list[bool] = []

    def ask() -> None:
        barrier.wait()
        allowed.append(limit.allow("203.0.113.9"))

    threads = [threading.Thread(target=ask) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert allowed.count(True) == MAX_INQUIRIES


# The page and the route


def test_with_the_flag_off_the_page_keeps_its_email_link_and_the_route_does_not_exist(
    session: Session,
) -> None:
    add_watch(session, SLUG)

    html = client.get(f"/watches/{SLUG}").text

    assert 'id="inquiry-name"' not in html
    assert 'href="mailto:' in html
    assert client.post(URL, data=VALID).status_code == 404
    assert saved(session) == []


@pytest.mark.usefixtures("flag_on", "watch")
def test_with_the_flag_on_the_page_has_the_form_and_the_button_leads_to_it() -> None:
    html = client.get(f"/watches/{SLUG}").text

    assert '<section id="inquiry"' in html
    assert 'href="#inquiry"' in html
    for field in ("name", "email", "phone", "message", "offer", "website"):
        assert f'name="{field}"' in html
    assert "We use these details only to reply to you about this watch." in html


@pytest.mark.usefixtures("flag_on", "watch")
def test_a_valid_inquiry_is_saved_and_the_buyer_sent_back_to_a_confirmation(
    session: Session,
) -> None:
    """Redirect after the POST (303), so refreshing the confirmation doesn't send it twice."""
    response = client.post(URL, data=VALID | {"phone": "214-555-0100", "offer": "$8,000"})

    assert response.status_code == 303
    assert response.headers["location"].endswith(f"/watches/{SLUG}?inquiry=sent#inquiry")

    [inquiry] = saved(session)
    assert inquiry.watch is not None and inquiry.watch.slug == SLUG
    assert inquiry.watch_label == "Halden Tidewater GMT, ref. HL-4021"
    assert (inquiry.name, inquiry.email, inquiry.phone) == (
        "Dana Reyes",
        VALID["email"],
        "214-555-0100",
    )
    assert inquiry.offer == 8000
    assert inquiry.message is None
    assert inquiry.status is InquiryStatus.NEW

    page = client.get(response.headers["location"]).text
    assert "Your inquiry about the Halden Tidewater GMT is with us." in page
    assert 'id="inquiry-name"' not in page


@pytest.mark.usefixtures("flag_on", "watch")
def test_with_htmx_the_confirmation_replaces_the_form_in_place(session: Session) -> None:
    response = client.post(URL, data=VALID, headers={"HX-Request": "true"})

    assert response.status_code == 200
    assert response.text.lstrip().startswith("<section")
    assert '<section id="inquiry" role="status"' in response.text
    assert "<html" not in response.text
    assert len(saved(session)) == 1


@pytest.mark.usefixtures("flag_on", "watch")
def test_mistakes_come_back_beside_their_fields_with_the_input_kept(session: Session) -> None:
    response = client.post(
        URL, data=VALID | {"email": "dana.example.com", "message": "Still available?"}
    )

    assert response.status_code == 422
    assert "<html" in response.text
    assert "That doesn&#39;t look like an email address." in response.text
    assert 'aria-describedby="inquiry-email-error"' in response.text
    assert 'value="Dana Reyes"' in response.text
    assert "Still available?</textarea>" in response.text
    assert saved(session) == []


@pytest.mark.usefixtures("flag_on", "watch")
def test_with_htmx_mistakes_come_back_as_the_form_alone_with_a_200(session: Session) -> None:
    """htmx doesn't swap a 4xx response in by default, so the errors come with a 200."""
    response = client.post(
        URL, data=VALID | {"email": "", "phone": ""}, headers={"HX-Request": "true"}
    )

    assert response.status_code == 200
    assert "<html" not in response.text
    assert "Please give an email or a phone number, so we can reply." in response.text
    assert 'aria-describedby="inquiry-contact-error"' in response.text
    assert saved(session) == []


@pytest.mark.usefixtures("flag_on", "watch")
def test_what_a_buyer_types_is_shown_as_text_never_run(session: Session) -> None:
    response = client.post(
        URL, data=VALID | {"name": '<script>alert("x")</script>', "email": "bad"}
    )

    assert "<script>alert" not in response.text
    assert "&lt;script&gt;" in response.text


@pytest.mark.usefixtures("flag_on", "watch")
def test_a_filled_in_honeypot_looks_sent_but_saves_nothing(session: Session) -> None:
    response = client.post(URL, data=VALID | {"website": "https://spam.example"})

    assert response.status_code == 303
    assert saved(session) == []


@pytest.mark.usefixtures("flag_on", "watch")
def test_past_the_hours_limit_inquiries_are_refused_and_the_input_kept(session: Session) -> None:
    for _ in range(MAX_INQUIRIES):
        assert client.post(URL, data=VALID).status_code == 303

    response = client.post(URL, data=VALID)

    assert response.status_code == 429
    assert "several inquiries in the last hour" in response.text
    assert 'value="Dana Reyes"' in response.text
    assert len(saved(session)) == MAX_INQUIRIES


@pytest.mark.usefixtures("flag_on", "watch")
def test_mistakes_do_not_use_up_the_limit(session: Session) -> None:
    """A buyer fixing a typo shouldn't be locked out for it."""
    for _ in range(MAX_INQUIRIES + 2):
        client.post(URL, data=VALID | {"email": "typo"})

    assert client.post(URL, data=VALID).status_code == 303


@pytest.mark.usefixtures("flag_on")
def test_a_sold_watch_takes_no_inquiries(session: Session) -> None:
    add_watch(session, SLUG, status=WatchStatus.SOLD)

    response = client.post(URL, data=VALID)

    assert response.status_code == 409
    assert "Ask us to source one" in response.text
    assert 'id="inquiry-name"' not in response.text
    assert saved(session) == []


@pytest.mark.usefixtures("flag_on")
def test_a_sold_watch_page_has_no_form(session: Session) -> None:
    add_watch(session, SLUG, status=WatchStatus.SOLD)

    assert 'id="inquiry-name"' not in client.get(f"/watches/{SLUG}").text


@pytest.mark.usefixtures("flag_on")
def test_an_inquiry_about_an_unknown_watch_is_a_404(session: Session) -> None:
    assert client.post("/watches/no-such-watch/inquiry", data=VALID).status_code == 404
    assert saved(session) == []

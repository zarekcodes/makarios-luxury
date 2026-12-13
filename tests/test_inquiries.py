"""The inquiry form (#31): its rules, its rate limit, the route that ties them to a page,
and the count and log line each inquiry leaves behind.

The route reads the rate limit through a dependency, so each test hands it a
fresh one, the same override that swaps in the test database.

The counters are the process's own and keep counting across tests, so the
telemetry tests compare a count before and after, never against a fixed number.
"""

import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.main import app
from app.models import Inquiry, InquiryStatus, WatchStatus
from app.routes.pages import get_inquiry_limit
from app.services.inquiries import (
    EMAIL_MAX,
    MAX_INQUIRIES,
    MESSAGE_MAX,
    NAME_MAX,
    OFFER_MAX,
    PHONE_MAX,
    InquiryForm,
    InquiryLimit,
    Outcome,
)
from tests.test_watch_detail_page import add_watch

client = TestClient(app, follow_redirects=False)

SLUG = "halden-tidewater-gmt"
URL = f"/watches/{SLUG}/inquiry"
VALID = {"name": "Dana Reyes", "email": "dana@example.com", "phone": "", "message": "", "offer": ""}


@pytest.fixture(autouse=True)
def fresh_limit(monkeypatch: pytest.MonkeyPatch) -> InquiryLimit:
    """Each test starts with no inquiries counted, so tests can't use up each other's hour."""
    limit = InquiryLimit()
    monkeypatch.setitem(app.dependency_overrides, get_inquiry_limit, lambda: limit)
    return limit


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
        ("email", "dana.example.com"),
        ("email", "dana@example"),
        ("email", "dana @example.com"),
        ("phone", "call me"),
        ("phone", "555-01"),
        ("offer", "abc"),
        ("offer", "-500"),
        ("offer", "8500.50"),
        # Characters str.isdigit() counts as digits but int() can't read.
        ("offer", "²"),
        ("offer", "①"),
    ],
)
def test_each_rule_names_the_field_it_is_about(field: str, value: str) -> None:
    checked = form(**{field: value})

    assert field in checked.errors
    assert not checked.is_valid


# Boundary value analysis: each limit is tested on both sides. The value right
# at the limit is accepted (below), and the first value past it is refused
# (beside it, in its own test), so an off-by-one in either direction fails one
# of the pair.
EMAIL_DOMAIN = "@example.com"


@pytest.mark.parametrize(
    ("field", "at_limit", "past_limit"),
    [
        pytest.param("name", "x" * NAME_MAX, "x" * (NAME_MAX + 1), id="name-length"),
        pytest.param(
            "email",
            "d" * (EMAIL_MAX - len(EMAIL_DOMAIN)) + EMAIL_DOMAIN,
            "d" * (EMAIL_MAX + 1 - len(EMAIL_DOMAIN)) + EMAIL_DOMAIN,
            id="email-length",
        ),
        # PHONE_MAX counts characters, separators included; 7 digits keeps the
        # digit rule satisfied so only the length decides.
        pytest.param(
            "phone",
            "1234567" + "." * (PHONE_MAX - 7),
            "1234567" + "." * (PHONE_MAX - 6),
            id="phone-length",
        ),
        pytest.param("phone", "1" * 7, "1" * 6, id="phone-fewest-digits"),
        pytest.param("phone", "1" * 15, "1" * 16, id="phone-most-digits"),
        pytest.param("message", "x" * MESSAGE_MAX, "x" * (MESSAGE_MAX + 1), id="message-length"),
        pytest.param("offer", "1", "0", id="smallest-offer"),
        pytest.param("offer", str(OFFER_MAX), str(OFFER_MAX + 1), id="largest-offer"),
    ],
)
def test_each_limit_accepts_its_edge_and_refuses_one_past_it(
    field: str, at_limit: str, past_limit: str
) -> None:
    accepted = form(**{field: at_limit})
    refused = form(**{field: past_limit})

    assert accepted.is_valid, accepted.errors
    assert field in refused.errors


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


@pytest.mark.usefixtures("watch")
def test_the_page_has_the_form_and_the_button_leads_to_it() -> None:
    html = client.get(f"/watches/{SLUG}").text

    assert '<section id="inquiry"' in html
    assert 'href="#inquiry"' in html
    for field in ("name", "email", "phone", "message", "offer", "website"):
        assert f'name="{field}"' in html
    assert "We use these details only to reply to you about this watch." in html


@pytest.mark.usefixtures("watch")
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


@pytest.mark.usefixtures("watch")
def test_with_htmx_the_confirmation_replaces_the_form_in_place(session: Session) -> None:
    response = client.post(URL, data=VALID, headers={"HX-Request": "true"})

    assert response.status_code == 200
    assert response.text.lstrip().startswith("<section")
    assert '<section id="inquiry" role="status"' in response.text
    assert "<html" not in response.text
    assert len(saved(session)) == 1


@pytest.mark.usefixtures("watch")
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


@pytest.mark.usefixtures("watch")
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


@pytest.mark.usefixtures("watch")
def test_what_a_buyer_types_is_shown_as_text_never_run(session: Session) -> None:
    response = client.post(
        URL, data=VALID | {"name": '<script>alert("x")</script>', "email": "bad"}
    )

    assert "<script>alert" not in response.text
    assert "&lt;script&gt;" in response.text


@pytest.mark.usefixtures("watch")
def test_a_filled_in_honeypot_looks_sent_but_saves_nothing(session: Session) -> None:
    response = client.post(URL, data=VALID | {"website": "https://spam.example"})

    assert response.status_code == 303
    assert saved(session) == []


@pytest.mark.usefixtures("watch")
def test_past_the_hours_limit_inquiries_are_refused_and_the_input_kept(session: Session) -> None:
    for _ in range(MAX_INQUIRIES):
        assert client.post(URL, data=VALID).status_code == 303

    response = client.post(URL, data=VALID)

    assert response.status_code == 429
    assert "several inquiries in the last hour" in response.text
    assert 'value="Dana Reyes"' in response.text
    assert len(saved(session)) == MAX_INQUIRIES


@pytest.mark.usefixtures("watch")
def test_mistakes_do_not_use_up_the_limit(session: Session) -> None:
    """A buyer fixing a typo shouldn't be locked out for it."""
    for _ in range(MAX_INQUIRIES + 2):
        client.post(URL, data=VALID | {"email": "typo"})

    assert client.post(URL, data=VALID).status_code == 303


def test_a_sold_watch_takes_no_inquiries(session: Session) -> None:
    add_watch(session, SLUG, status=WatchStatus.SOLD)

    response = client.post(URL, data=VALID)

    assert response.status_code == 409
    assert "Ask us to source one" in response.text
    assert 'id="inquiry-name"' not in response.text
    assert saved(session) == []


def test_a_sold_watch_page_has_no_form(session: Session) -> None:
    add_watch(session, SLUG, status=WatchStatus.SOLD)

    assert 'id="inquiry-name"' not in client.get(f"/watches/{SLUG}").text


def test_an_inquiry_about_an_unknown_watch_is_a_404(session: Session) -> None:
    assert client.post("/watches/no-such-watch/inquiry", data=VALID).status_code == 404
    assert saved(session) == []


# What each inquiry leaves behind: a count and a log line


def count(outcome: str) -> float:
    return REGISTRY.get_sample_value("makarios_inquiries_total", {"outcome": outcome}) or 0.0


def save_timings() -> float:
    return REGISTRY.get_sample_value("makarios_inquiry_save_seconds_count") or 0.0


def inquiry_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "makarios.inquiries"]


@pytest.mark.usefixtures("watch")
def test_a_saved_inquiry_is_counted_timed_and_logged_without_the_buyers_details(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="makarios.inquiries")
    before, timed = count("saved"), save_timings()

    client.post(URL, data=VALID | {"phone": "214-555-0100", "offer": "8,000"})

    assert count("saved") == before + 1
    assert save_timings() == timed + 1
    [record] = inquiry_lines(caplog)
    [inquiry] = saved(session)
    assert record.levelno == logging.INFO
    line = record.getMessage()
    assert line.startswith(f"inquiry saved outcome=saved id={inquiry.id} watch={SLUG} ")
    assert "contact=both offer=yes save_ms=" in line
    for private in ("Dana", "dana@example.com", "555", "8000", "8,000"):
        assert private not in line


@pytest.mark.usefixtures("watch")
@pytest.mark.parametrize(
    ("changes", "outcome", "detail"),
    [
        ({"website": "https://spam.example"}, "spam", ""),
        ({"name": "", "email": "typo"}, "invalid", " fields=email,name"),
    ],
)
def test_an_inquiry_turned_away_is_counted_and_logged(
    caplog: pytest.LogCaptureFixture, changes: dict[str, str], outcome: str, detail: str
) -> None:
    caplog.set_level(logging.INFO, logger="makarios.inquiries")
    before = count(outcome)

    client.post(URL, data=VALID | changes)

    assert count(outcome) == before + 1
    [record] = inquiry_lines(caplog)
    assert record.levelno == logging.INFO
    assert record.getMessage() == f"inquiry not saved outcome={outcome} watch={SLUG}{detail}"


def test_an_inquiry_about_a_sold_watch_is_counted_and_logged(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    add_watch(session, SLUG, status=WatchStatus.SOLD)
    caplog.set_level(logging.INFO, logger="makarios.inquiries")
    before = count("sold")

    client.post(URL, data=VALID)

    assert count("sold") == before + 1
    [record] = inquiry_lines(caplog)
    assert record.getMessage() == f"inquiry not saved outcome=sold watch={SLUG}"


@pytest.mark.usefixtures("watch")
def test_a_rate_limited_inquiry_is_a_warning_naming_the_address(
    caplog: pytest.LogCaptureFixture,
) -> None:
    for _ in range(MAX_INQUIRIES):
        client.post(URL, data=VALID)
    caplog.set_level(logging.INFO, logger="makarios.inquiries")
    caplog.clear()
    before = count("rate_limited")

    client.post(URL, data=VALID)

    assert count("rate_limited") == before + 1
    [record] = inquiry_lines(caplog)
    assert record.levelno == logging.WARNING
    assert record.getMessage().startswith(
        f"inquiry not saved outcome=rate_limited watch={SLUG} address="
    )


@pytest.mark.usefixtures("watch")
def test_a_save_that_fails_is_counted_timed_and_logged_with_its_traceback(
    session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The one outcome where a buyer's inquiry is lost, so it's an ERROR, and still raised."""

    def database_down() -> None:
        raise OperationalError("INSERT INTO inquiries", {}, Exception("connection refused"))

    monkeypatch.setattr(session, "commit", database_down)
    caplog.set_level(logging.INFO, logger="makarios.inquiries")
    failed, saves, timed = count("failed"), count("saved"), save_timings()

    with pytest.raises(OperationalError):
        client.post(URL, data=VALID)

    assert count("failed") == failed + 1
    assert count("saved") == saves
    assert save_timings() == timed + 1
    [record] = inquiry_lines(caplog)
    assert record.levelno == logging.ERROR
    assert record.getMessage().startswith(f"inquiry save failed outcome=failed watch={SLUG} ")
    assert record.exc_info is not None


def test_every_outcome_is_reported_from_the_start() -> None:
    """So a dashboard reads 0 failures, rather than no data, until the first one."""
    for outcome in Outcome:
        assert (
            REGISTRY.get_sample_value("makarios_inquiries_total", {"outcome": outcome}) is not None
        )

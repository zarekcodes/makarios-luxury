"""The OpenAPI spec at /docs (development only) matches what the routes really answer.

Each status code the spec promises for the inquiry route is produced by a real
request here, so the documentation can't drift from the behavior unnoticed.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.models import Watch, WatchStatus
from app.routes.pages import get_inquiry_limit
from app.services.inquiries import InquiryLimit

client = TestClient(app, follow_redirects=False)

INQUIRY = "/watches/{slug}/inquiry"
VALID = {"name": "Ada Buyer", "email": "ada@example.com"}


def spec_codes(path: str, method: str) -> set[int]:
    return {int(code) for code in app.openapi()["paths"][path][method]["responses"]}


def test_every_page_route_is_in_the_spec() -> None:
    paths = app.openapi()["paths"]

    assert {"/", "/watches", "/watches/{slug}", INQUIRY, "/api/health"} <= set(paths)


def test_the_inquiry_route_documents_every_answer_it_gives() -> None:
    assert spec_codes(INQUIRY, "post") == {200, 303, 404, 409, 422, 429}


@pytest.fixture
def watches(session: Session) -> tuple[Watch, Watch]:
    """An available watch and a sold one."""
    rows = session.query(Watch).all()
    available = next(w for w in rows if w.is_available)
    sold = next(w for w in rows if w is not available)
    sold.status = WatchStatus.SOLD
    session.commit()
    return available, sold


def test_each_documented_code_is_one_the_route_really_returns(
    watches: tuple[Watch, Watch],
) -> None:
    available, sold = watches
    one_an_hour = InquiryLimit(max_inquiries=1)
    app.dependency_overrides[get_inquiry_limit] = lambda: one_an_hour
    url = INQUIRY.format(slug=available.slug)

    seen = {
        client.post(url, data=VALID).status_code,  # sent: 303
        client.post(url, data={"name": ""}).status_code,  # something typed is wrong: 422
        client.post(url, data=VALID).status_code,  # over the hour's limit: 429
        client.post(url, data=VALID, headers={"HX-Request": "true"}).status_code,  # htmx: 200
        client.post(INQUIRY.format(slug=sold.slug), data=VALID).status_code,  # sold: 409
        client.post(INQUIRY.format(slug="no-such-watch"), data=VALID).status_code,  # 404
    }

    assert seen == spec_codes(INQUIRY, "post")

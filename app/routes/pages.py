"""HTML page routes. These render Jinja templates.

A request carrying the HX-Request header gets just the fragment it swaps, from
templates/partials/; any other request gets the full page. The inquiry form
(#31) is the first route that does this.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.admin import client_address
from app.config import Settings, get_settings
from app.db import SessionDep
from app.models import Watch
from app.paths import templates
from app.services.catalog import get_catalog_watches, get_watch_by_slug
from app.services.featured import get_featured_watches
from app.services.inquiries import (
    HONEYPOT,
    InquiryForm,
    InquiryLimit,
    Outcome,
    record_not_saved,
    save_inquiry,
)

# In the OpenAPI spec at /docs (development only), so the contract each route
# keeps (its status codes and what each one means) is written down where a
# reader of the API looks first, not only in docstrings and tests.
router = APIRouter(tags=["pages"])

HTML = {"text/html": {}}

# Settings as a dependency rather than a call to get_settings() inside the
# route, so a test can hand a route its own settings through
# app.dependency_overrides, the way tests already swap the database.
SettingsDep = Annotated[Settings, Depends(get_settings)]

# One limit for the whole app, so every request counts against the same
# window. A dependency, so each test can start from a fresh one.
_inquiry_limit = InquiryLimit()


def get_inquiry_limit() -> InquiryLimit:
    return _inquiry_limit


InquiryLimitDep = Annotated[InquiryLimit, Depends(get_inquiry_limit)]

# Every field optional at this layer: a missing one is an empty string, which
# InquiryForm turns into a message beside that field rather than a bare 422.
FormText = Annotated[str, Form()]


# A plain `def`, not `async def`: the database calls block while they wait,
# and FastAPI runs a plain `def` on a thread pool so other requests carry on
# meanwhile. Inside an `async def` they would stall the whole server.
@router.get("/", response_class=HTMLResponse)
def home(request: Request, session: SessionDep) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "pages/home.html",
        {"watches": get_featured_watches(session)},
    )


@router.get("/watches", response_class=HTMLResponse)
def catalog(request: Request, session: SessionDep) -> HTMLResponse:
    """The catalog listing (#25): every watch that isn't sold."""
    return templates.TemplateResponse(
        request,
        "pages/catalog.html",
        {"watches": get_catalog_watches(session)},
    )


@router.get(
    "/watches/{slug}",
    response_class=HTMLResponse,
    responses={404: {"description": "No watch has this slug.", "content": HTML}},
)
def watch_detail(
    request: Request, slug: str, session: SessionDep, inquiry: str = ""
) -> HTMLResponse:
    """The watch detail page (#27). An unknown slug is a 404; a sold watch's page stays up.

    ?inquiry=sent is where a buyer lands after sending the form without
    JavaScript: the page shows the confirmation in the form's place.
    """
    watch = _watch_or_404(session, slug)
    return _detail_page(request, watch, sent=inquiry == "sent")


@router.post(
    "/watches/{slug}/inquiry",
    response_class=HTMLResponse,
    responses={
        200: {"description": "htmx only: the confirmation, or the form with its errors."},
        303: {"description": "Sent, without htmx: back to the watch's page, confirmed."},
        404: {"description": "No watch has this slug.", "content": HTML},
        409: {"description": "The watch is sold: no form, sourcing instead.", "content": HTML},
        422: {"description": "Something typed is wrong: the form again, kept.", "content": HTML},
        429: {"description": "Over 5 inquiries this hour from this address.", "content": HTML},
    },
)
def send_inquiry(
    request: Request,
    slug: str,
    session: SessionDep,
    settings: SettingsDep,
    limit: InquiryLimitDep,
    name: FormText = "",
    email: FormText = "",
    phone: FormText = "",
    message: FormText = "",
    offer: FormText = "",
    website: FormText = "",
) -> Response:
    """A buyer's inquiry from a watch's page (#31).

    The checks run in this order, and each answers differently:

    1. A sold watch takes no inquiries (409): its page offers sourcing instead.
    2. The honeypot is filled in: a bot. It gets the confirmation, so it
       learns nothing, and nothing is saved.
    3. Anything wrong with what was typed: the form again, values kept, a
       message beside each field (422).
    4. Too many from this address this hour (429). Counted only now, so a
       buyer fixing a typo doesn't use up their allowance.
    5. Saved, then confirmed.

    Each step counts and logs its outcome (see Outcome in services/inquiries.py).

    Without JavaScript, a sent inquiry redirects back to the page (303, so a
    refresh doesn't send it twice). With htmx, the confirmation replaces the
    form in place. htmx doesn't swap in a 4xx response by default, so an htmx
    request with errors gets them with a 200.
    """
    watch = _watch_or_404(session, slug)
    htmx = request.headers.get("HX-Request") == "true"
    form = InquiryForm.read(
        {
            "name": name,
            "email": email,
            "phone": phone,
            "message": message,
            "offer": offer,
            HONEYPOT: website,
        }
    )

    if watch.is_sold:
        record_not_saved(Outcome.SOLD, watch)
        return _detail_page(request, watch, status_code=409)
    if form.is_spam:
        record_not_saved(Outcome.SPAM, watch)
        return _sent(request, watch, htmx)
    if not form.is_valid:
        record_not_saved(Outcome.INVALID, watch, fields=",".join(sorted(form.errors)))
        return _form_again(request, watch, form, htmx, status_code=422)
    address = client_address(request, settings.proxy_hops)
    if not limit.allow(address):
        record_not_saved(Outcome.RATE_LIMITED, watch, address=address)
        form.errors["form"] = (
            "You've sent us several inquiries in the last hour. Please try again later, "
            "or message us on Instagram."
        )
        return _form_again(request, watch, form, htmx, status_code=429)

    save_inquiry(session, watch, form)
    return _sent(request, watch, htmx)


def _watch_or_404(session: SessionDep, slug: str) -> Watch:
    watch = get_watch_by_slug(session, slug)
    if watch is None:
        raise HTTPException(status_code=404)
    return watch


def _detail_page(
    request: Request,
    watch: Watch,
    form: InquiryForm | None = None,
    sent: bool = False,
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "pages/watch_detail.html",
        {
            "watch": watch,
            "form": form or InquiryForm(),
            "sent": sent,
        },
        status_code=status_code,
    )


def _form_again(
    request: Request,
    watch: Watch,
    form: InquiryForm,
    htmx: bool,
    status_code: int,
) -> HTMLResponse:
    if htmx:
        return templates.TemplateResponse(
            request, "partials/inquiry_form.html", {"watch": watch, "form": form}
        )
    return _detail_page(request, watch, form=form, status_code=status_code)


def _sent(request: Request, watch: Watch, htmx: bool) -> Response:
    if htmx:
        return templates.TemplateResponse(request, "partials/inquiry_sent.html", {"watch": watch})
    url = request.url_for("watch_detail", slug=watch.slug).include_query_params(inquiry="sent")
    return RedirectResponse(f"{url}#inquiry", status_code=303)

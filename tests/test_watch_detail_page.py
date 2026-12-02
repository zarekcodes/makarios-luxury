"""The watch detail page (#27) at /watches/<slug>, and the cards that link to it."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.main import app
from app.models import BoxPapers, Condition, Photo, Watch, WatchStatus
from tests.test_landing import mailto_subjects

client = TestClient(app)

# One of the placeholder watches the test database is seeded with.
SEEDED_SLUG = "aurelian-meridian-chronograph"


def add_watch(
    session: Session,
    slug: str,
    *,
    status: WatchStatus = WatchStatus.AVAILABLE,
    price: int | None = 8450,
    year: int | None = 2019,
    photos: list[Photo] | None = None,
) -> None:
    session.add(
        Watch(
            slug=slug,
            brand="Halden",
            model="Tidewater GMT",
            reference="HL-4021",
            year=year,
            condition=Condition.VERY_GOOD,
            box_papers=BoxPapers.BOX_AND_PAPERS,
            price=price,
            status=status,
            photos=photos or [],
        )
    )
    session.commit()
    # The page shares this session, so without this it would be handed the
    # objects built above, photos in the order they were listed. Expiring them
    # makes it load the watch from the database, as a real request does.
    session.expire_all()


def photo(position: int, image: str = "placeholder/watch-01") -> Photo:
    return Photo(image=image, alt=f"The watch, view {position}", position=position)


def viewer_of(html: str, n: int) -> str:
    """Photo n's viewer (#86), up to the next viewer or the end of the gallery."""
    start = html.index(f'<div id="view-{n}"')
    next_viewer = html.find('<div id="view-', start + 1)
    end = next_viewer if next_viewer != -1 else html.index("</section>", start)
    return html[start:end]


def gallery_of(html: str) -> str:
    """The main row of photos, without the thumbnails under it."""
    start = html.index('aria-label="Photos of the Halden Tidewater GMT"')
    return html[start : html.index("</ol>", start)]


def test_the_detail_page_renders() -> None:
    response = client.get(f"/watches/{SEEDED_SLUG}")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_the_detail_page_is_open_to_search_engines() -> None:
    """The flag's noindex went with the flag, now the page is finished."""
    assert 'name="robots"' not in client.get(f"/watches/{SEEDED_SLUG}").text


def detail_links(html: str) -> list[str]:
    """The page's links to a watch's detail page."""
    return [h for h in re.findall(r'href="([^"]+)"', html) if re.search(r"/watches/[^/#]+$", h)]


@pytest.mark.parametrize("page", ["/", "/watches"])
def test_every_card_links_to_its_watchs_page(page: str) -> None:
    html = client.get(page).text

    links = detail_links(html)
    assert links, "expected the cards to link to detail pages"
    assert len(links) == len(set(links)), "one link per card"
    assert len(links) == html.count("<article")
    for link in links:
        assert client.get(link).status_code == 200


def test_a_card_still_offers_inquiry_by_email() -> None:
    """The card's link covers it, but Inquire sits above it and keeps opening the email."""
    html = client.get("/watches").text

    inquiries = [subject for subject in mailto_subjects(html) if subject.startswith("Inquiry: ")]
    assert len(inquiries) == html.count("<article")


def test_the_page_shows_the_watch_it_is_for(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt")

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "<h1" in html and "Halden Tidewater GMT</h1>" in html
    for detail in ("HL-4021", "2019", "Very Good", "Box and papers", "Available", "$8,450"):
        assert detail in html


def test_the_page_title_and_description_name_the_watch(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt")

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "<title>Halden Tidewater GMT · Makarios Luxury</title>" in html
    assert '<meta name="description" content="Halden Tidewater GMT, ref. HL-4021' in html


def test_a_watch_priced_on_request_says_so(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", price=None)

    assert "Price on request" in client.get("/watches/halden-tidewater-gmt").text


def test_an_undocumented_year_is_not_printed_as_none(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", year=None)

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "Not documented" in html
    assert ">None<" not in html


def test_a_watch_on_hold_says_so(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", status=WatchStatus.ON_HOLD)

    assert "On hold" in client.get("/watches/halden-tidewater-gmt").text


def test_a_sold_watch_keeps_its_page(session: Session) -> None:
    """Links to it have been shared, so they must not break once it sells."""
    add_watch(session, "halden-tidewater-gmt", status=WatchStatus.SOLD)

    response = client.get("/watches/halden-tidewater-gmt")

    assert response.status_code == 200
    assert "Sold" in response.text


def test_an_unknown_slug_is_a_404() -> None:
    response = client.get("/watches/no-such-watch")

    assert response.status_code == 404
    assert response.json() == client.get("/no-such-page").json()


def test_the_gallery_shows_every_photo_in_position_order_with_its_alt_text(
    session: Session,
) -> None:
    """Order comes from each photo's position, not from the order they were saved in."""
    add_watch(session, "halden-tidewater-gmt", photos=[photo(2), photo(0), photo(1)])

    gallery = gallery_of(client.get("/watches/halden-tidewater-gmt").text)

    positions = [gallery.index(f'alt="The watch, view {n}"') for n in (0, 1, 2)]
    assert positions == sorted(positions)


def test_only_the_first_photo_loads_at_once(session: Session) -> None:
    """The first photo is the page's largest image; lazy-loading it would slow the page."""
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0), photo(1), photo(2)])

    gallery = gallery_of(client.get("/watches/halden-tidewater-gmt").text)

    first_img = gallery[gallery.index("<img") : gallery.index(">", gallery.index("<img"))]
    assert 'alt="The watch, view 0"' in first_img
    assert 'fetchpriority="high"' in first_img
    assert gallery.count('fetchpriority="high"') == 1
    assert gallery.count('loading="lazy"') == 2


def test_each_thumbnail_links_to_its_photo(session: Session) -> None:
    """Plain links to each photo's id, so tapping one works without JavaScript."""
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0), photo(1), photo(2)])

    html = client.get("/watches/halden-tidewater-gmt").text

    for n in (1, 2, 3):
        assert f'id="photo-{n}"' in html
        assert f'href="#photo-{n}"' in html
        assert f"Photo {n} of 3" in html


def test_a_single_photo_has_no_thumbnails(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0)])

    html = client.get("/watches/halden-tidewater-gmt").text

    assert 'alt="The watch, view 0"' in html
    assert 'aria-label="Choose a photo"' not in html


def test_a_watch_with_no_photos_has_no_gallery(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt")

    response = client.get("/watches/halden-tidewater-gmt")

    assert response.status_code == 200
    assert "Photos of the Halden Tidewater GMT" not in response.text
    assert 'id="photo-1"' not in response.text


def test_an_owners_upload_is_served_from_media(session: Session) -> None:
    """Uploads live in media storage (#68), the placeholder photos under /static."""
    add_watch(
        session,
        "halden-tidewater-gmt",
        photos=[photo(0, image="uploads/abc123"), photo(1)],
    )

    gallery = gallery_of(client.get("/watches/halden-tidewater-gmt").text)

    assert "/media/uploads/abc123-800.webp" in gallery
    assert "/static/img/placeholder/watch-01-800.webp" in gallery


def test_tapping_a_photo_opens_it_in_the_viewer(session: Session) -> None:
    """A plain link to the photo's viewer, which CSS shows once the URL points at it."""
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0), photo(1)])

    html = client.get("/watches/halden-tidewater-gmt").text
    gallery = gallery_of(html)

    for n, position in ((1, 0), (2, 1)):
        assert f'href="#view-{n}"' in gallery
        viewer = viewer_of(html, n)
        assert f'alt="The watch, view {position}"' in viewer
        assert f"{n} of 2" in viewer


def test_the_viewers_images_wait_until_a_viewer_opens(session: Session) -> None:
    """Hidden and lazy, so the browser doesn't fetch them with the page."""
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0), photo(1)])

    html = client.get("/watches/halden-tidewater-gmt").text

    for n in (1, 2):
        viewer = viewer_of(html, n)
        assert 'loading="lazy"' in viewer
        assert "fetchpriority" not in viewer


def test_the_arrows_step_between_photos_and_stop_at_the_ends(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0), photo(1), photo(2)])

    html = client.get("/watches/halden-tidewater-gmt").text
    first, middle, last = (viewer_of(html, n) for n in (1, 2, 3))

    assert "Previous photo" not in first
    assert 'href="#view-2"' in first and "Next photo" in first
    assert 'href="#view-1"' in middle and "Previous photo" in middle
    assert 'href="#view-3"' in middle and "Next photo" in middle
    assert 'href="#view-2"' in last and "Previous photo" in last
    assert "Next photo" not in last


def test_closing_the_viewer_returns_to_the_photo_it_showed(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0), photo(1)])

    html = client.get("/watches/halden-tidewater-gmt").text

    for n in (1, 2):
        viewer = viewer_of(html, n)
        assert f'href="#photo-{n}"' in viewer
        assert "Close the photo viewer" in viewer


def test_a_single_photos_viewer_has_no_arrows(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", photos=[photo(0)])

    viewer = viewer_of(client.get("/watches/halden-tidewater-gmt").text, 1)

    assert "Close the photo viewer" in viewer
    assert "Previous photo" not in viewer
    assert "Next photo" not in viewer


def test_a_watch_with_no_photos_has_no_viewer(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt")

    assert 'id="view-' not in client.get("/watches/halden-tidewater-gmt").text


def watch_inquiries(html: str) -> list[str]:
    """Subjects of the page's email links about a specific watch, decoded."""
    return [subject for subject in mailto_subjects(html) if subject.startswith("Inquiry: ")]


@pytest.mark.parametrize("status", [WatchStatus.AVAILABLE, WatchStatus.ON_HOLD])
def test_a_watch_for_sale_can_be_inquired_about(session: Session, status: WatchStatus) -> None:
    """The button leads to the page's inquiry form (#31), or Instagram; the form replaces email."""
    add_watch(session, "halden-tidewater-gmt", status=status)

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "Inquire about this watch" in html
    assert 'href="#inquiry"' in html
    assert 'id="inquiry-name"' in html
    assert watch_inquiries(html) == []
    assert f'href="{get_settings().instagram_dm_url}"' in html


def test_the_reference_is_printed_for_buyers_who_message_instead(session: Session) -> None:
    """An Instagram message can't carry a subject, so the page gives the buyer the reference."""
    add_watch(session, "halden-tidewater-gmt")

    assert "Mention ref. HL-4021" in client.get("/watches/halden-tidewater-gmt").text


def test_a_sold_watch_cannot_be_inquired_about(session: Session) -> None:
    add_watch(session, "halden-tidewater-gmt", status=WatchStatus.SOLD)

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "Inquire about this watch" not in html
    assert watch_inquiries(html) == []
    assert "Mention ref." not in html


def test_a_sold_watch_offers_to_source_another(session: Session) -> None:
    """The subject names the watch, so the owner knows what the buyer wants found."""
    add_watch(session, "halden-tidewater-gmt", status=WatchStatus.SOLD)

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "Looking for another Halden Tidewater GMT?" in html
    assert "Sourcing request: Halden Tidewater GMT, ref. HL-4021" in mailto_subjects(html)
    assert f'href="{get_settings().instagram_dm_url}"' in html


@pytest.mark.parametrize("status", [WatchStatus.AVAILABLE, WatchStatus.ON_HOLD])
def test_a_watch_for_sale_does_not_offer_sourcing(session: Session, status: WatchStatus) -> None:
    add_watch(session, "halden-tidewater-gmt", status=status)

    html = client.get("/watches/halden-tidewater-gmt").text

    assert "Ask us to source one" not in html
    assert not any(s.startswith("Sourcing request") for s in mailto_subjects(html))

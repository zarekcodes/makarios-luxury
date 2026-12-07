"""Buyers' inquiries (#31): checking what they typed, limiting how often, and saving it.

The rules live here rather than in the route, so the route only turns a
request into a call and a call's result into a page.

Every check happens on the server. The form's HTML attributes (required,
type="email") help a buyer as they type, but a request can skip the form
entirely, so nothing here trusts them.
"""

import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.models import Inquiry, Watch
from app.services.login_throttle import LoginThrottle

NAME_MAX = 120
EMAIL_MAX = 254  # the longest address the mail standards allow
PHONE_MAX = 40
MESSAGE_MAX = 2000
OFFER_MAX = 10_000_000  # whole dollars; anything above is a typo, not an offer

# The field a person never sees. A bot filling in every input fills this one
# too, and gives itself away (see InquiryForm.is_spam).
HONEYPOT = "website"

# Deliberately loose: something@something.something, with no spaces. Real
# validation of an address is sending to it; this only catches typos such as a
# missing @ or a name typed in the wrong box.
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# Digits plus the punctuation people type in phone numbers: +1 (214) 555-0100.
PHONE_PATTERN = re.compile(r"[0-9+()\-. ]+")
PHONE_DIGITS = (7, 15)  # the shortest local number to the longest international one


@dataclass
class InquiryForm:
    """What a buyer typed, cleaned up, and anything wrong with it.

    Built from the raw form by InquiryForm.read. The values are kept even when
    there are errors, so the page can show the form again as the buyer left it.
    """

    name: str = ""
    email: str = ""
    phone: str = ""
    message: str = ""
    offer: str = ""
    honeypot: str = ""
    # Field name -> what's wrong with it, in words for the buyer.
    errors: dict[str, str] = field(default_factory=dict)

    @classmethod
    def read(cls, data: Mapping[str, str]) -> "InquiryForm":
        form = cls(
            name=data.get("name", "").strip(),
            email=data.get("email", "").strip(),
            phone=data.get("phone", "").strip(),
            message=data.get("message", "").strip(),
            offer=data.get("offer", "").strip(),
            honeypot=data.get(HONEYPOT, "").strip(),
        )
        form._check()
        return form

    @property
    def is_valid(self) -> bool:
        return not self.errors

    @property
    def is_spam(self) -> bool:
        return bool(self.honeypot)

    @property
    def offer_dollars(self) -> int | None:
        """The offer in whole dollars, once it has passed the checks; None for no offer."""
        digits = self.offer.replace("$", "").replace(",", "").strip()
        return int(digits) if digits else None

    def _check(self) -> None:
        errors = self.errors
        # A line break in a one-line field has no innocent use, and in the
        # owners' notification email (#32) it could start a forged header.
        for name in ("name", "email", "phone", "offer"):
            if "\n" in getattr(self, name) or "\r" in getattr(self, name):
                errors[name] = "Please keep this to one line."

        if not self.name:
            errors["name"] = "Please tell us your name."
        elif len(self.name) > NAME_MAX:
            errors["name"] = f"Please keep your name under {NAME_MAX} characters."

        if self.email and "email" not in errors:
            if len(self.email) > EMAIL_MAX or not EMAIL_PATTERN.fullmatch(self.email):
                errors["email"] = "That doesn't look like an email address."
        if self.phone and "phone" not in errors:
            digits = sum(ch.isdigit() for ch in self.phone)
            low, high = PHONE_DIGITS
            if (
                len(self.phone) > PHONE_MAX
                or not PHONE_PATTERN.fullmatch(self.phone)
                or not low <= digits <= high
            ):
                errors["phone"] = "That doesn't look like a phone number."
        if not self.email and not self.phone:
            errors["contact"] = "Please give an email or a phone number, so we can reply."

        if len(self.message) > MESSAGE_MAX:
            errors["message"] = f"Please keep your message under {MESSAGE_MAX:,} characters."

        if self.offer and "offer" not in errors:
            digits = self.offer.replace("$", "").replace(",", "").strip()
            # isdecimal, not isdigit: isdigit also accepts "²" and "①", which
            # int() can't read, so an offer of "²" would crash the page.
            if not digits.isdecimal() or not 0 < int(digits) <= OFFER_MAX:
                errors["offer"] = "Please enter your offer in whole dollars, like 8,500."


def save_inquiry(session: Session, watch: Watch, form: InquiryForm) -> Inquiry:
    """Store a valid inquiry. Saved before anything else happens, so none is lost."""
    if not form.is_valid:
        raise ValueError("save_inquiry needs a form that passed its checks")
    inquiry = Inquiry(
        watch=watch,
        watch_label=f"{watch.name}, ref. {watch.reference}",
        name=form.name,
        email=form.email or None,
        phone=form.phone or None,
        message=form.message or None,
        offer=form.offer_dollars,
    )
    session.add(inquiry)
    session.commit()
    return inquiry


MAX_INQUIRIES = 5
WINDOW_SECONDS = 60 * 60


class InquiryLimit:
    """At most MAX_INQUIRIES inquiries an hour from one address.

    The login throttle's sliding window (see services/login_throttle.py),
    counting inquiries instead of failed logins. A buyer asking about several
    watches stays well under it; a script posting all day doesn't.

    The throttle isn't thread-safe, because the login handler runs on the
    event loop's one thread. The inquiry route is a plain `def`, which FastAPI
    runs on a pool of threads, so two inquiries can arrive at the same moment.
    Without the lock, both could read "4 so far" and both be let in. The lock
    makes check-then-count one step.
    """

    def __init__(
        self,
        max_inquiries: int = MAX_INQUIRIES,
        window_seconds: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window = LoginThrottle(max_inquiries, window_seconds, clock)
        self._lock = threading.Lock()

    def allow(self, address: str) -> bool:
        """Count one inquiry from address, or refuse it once the hour's limit is reached."""
        with self._lock:
            if self._window.is_refused(address):
                return False
            self._window.record_failure(address)
            return True

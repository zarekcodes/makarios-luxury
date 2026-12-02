"""A buyer's inquiry about a watch, and where the owners are with it."""

import enum
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.watch import Watch, choice


class InquiryStatus(enum.StrEnum):
    """Where the owners are with an inquiry, in the order it moves."""

    NEW = "New"
    CONTACTED = "Contacted"
    CLOSED = "Closed"


class Inquiry(Base):
    """One buyer's question or offer about one watch (#31), tracked in the admin (#33).

    The first personal data the site stores: a name, and an email, a phone
    number or both. Nothing else about the buyer is kept, not even the address
    they sent it from (the rate limit counts that in memory only).
    """

    __tablename__ = "inquiries"

    id: Mapped[int] = mapped_column(primary_key=True)
    # SET NULL, not CASCADE: removing a watch (#69) mustn't take the owners'
    # record of who asked about it with it.
    watch_id: Mapped[int | None] = mapped_column(
        ForeignKey("watches.id", ondelete="SET NULL"), index=True
    )
    # The watch as the buyer saw it, e.g. "Rolex Submariner 40mm, ref. 124060".
    # A snapshot, so a later rename or removal doesn't change what was asked about.
    watch_label: Mapped[str] = mapped_column(String(200))

    name: Mapped[str] = mapped_column(String(120))
    # At least one of email and phone is set; the form refuses neither.
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(Text)
    # Whole US dollars, like Watch.price. None means no offer was made.
    offer: Mapped[int | None]

    status: Mapped[InquiryStatus] = mapped_column(
        choice(InquiryStatus), default=InquiryStatus.NEW, index=True
    )
    # The owners' own notes, never shown to the buyer.
    notes: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    watch: Mapped[Watch | None] = relationship()

    @property
    def contact(self) -> str:
        """How to reach the buyer, for the admin's list: "email · phone", or whichever there is."""
        return " · ".join(part for part in (self.email, self.phone) if part)

    @property
    def offer_label(self) -> str:
        return f"${self.offer:,}" if self.offer is not None else ""

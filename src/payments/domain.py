"""Payment rules and storage. No HTTP here."""

import uuid
from collections import OrderedDict
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Demo rule: larger synthetic payments are declined, so that both outcomes can be shown.
DECLINE_ABOVE_MINOR = 1_000_000


class Currency(StrEnum):
    INR = "INR"
    USD = "USD"
    EUR = "EUR"


class PaymentStatus(StrEnum):
    AUTHORISED = "authorised"
    DECLINED = "declined"


class PaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_id: uuid.UUID
    amount_minor: Annotated[int, Field(strict=True, gt=0, le=100_000_000)]
    currency: Currency


class Payment(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    amount_minor: int
    currency: Currency
    status: PaymentStatus
    created_at: datetime


class IdempotencyConflict(Exception):
    """The same key was used with different payment details."""


class PaymentStore:
    """In-memory storage: lost on restart and not shared between replicas.

    The oldest entries are dropped at `capacity`, so memory use stays bounded.
    """

    def __init__(self, capacity: int = 10_000) -> None:
        self._capacity = capacity
        self._by_key: OrderedDict[str, tuple[PaymentRequest, Payment]] = OrderedDict()
        self._by_id: dict[uuid.UUID, Payment] = {}

    def create(self, key: str, request: PaymentRequest) -> tuple[Payment, bool]:
        """Return the payment and whether it is new. Repeating a key never pays twice."""
        if existing := self._by_key.get(key):
            earlier_request, payment = existing
            if earlier_request != request:
                raise IdempotencyConflict
            return payment, False
        declined = request.amount_minor > DECLINE_ABOVE_MINOR
        payment = Payment(
            id=uuid.uuid4(),
            order_id=request.order_id,
            amount_minor=request.amount_minor,
            currency=request.currency,
            status=PaymentStatus.DECLINED if declined else PaymentStatus.AUTHORISED,
            created_at=datetime.now(UTC),
        )
        if len(self._by_key) >= self._capacity:
            _, (_, oldest) = self._by_key.popitem(last=False)
            del self._by_id[oldest.id]
        self._by_key[key] = (request, payment)
        self._by_id[payment.id] = payment
        return payment, True

    def get(self, payment_id: uuid.UUID) -> Payment | None:
        return self._by_id.get(payment_id)

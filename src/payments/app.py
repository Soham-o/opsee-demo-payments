"""HTTP interface of the payments service."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, Response

from payments.domain import IdempotencyConflict, Payment, PaymentRequest, PaymentStore
from payments.runtime import RuntimeSettings, ServiceError, create_base_app, fault_gate

SERVICE = "payments"
IdempotencyKey = Annotated[str, Header(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")]


def create_app(
    settings: RuntimeSettings | None = None, store: PaymentStore | None = None
) -> FastAPI:
    settings = settings or RuntimeSettings.from_env(SERVICE)
    payments = store or PaymentStore()
    app = create_base_app(settings, title="OP.see demo: payments")
    router = APIRouter(tags=["payments"], dependencies=[Depends(fault_gate(settings))])

    @router.post("/payments", status_code=201, responses={200: {"model": Payment}})
    async def create_payment(
        body: PaymentRequest, response: Response, idempotency_key: IdempotencyKey
    ) -> Payment:
        try:
            payment, created = payments.create(idempotency_key, body)
        except IdempotencyConflict:
            raise ServiceError(
                422, "idempotency_key_reused", "This key was used with different payment details"
            ) from None
        if not created:
            response.status_code = 200
        return payment

    @router.get("/payments/{payment_id}")
    async def read_payment(payment_id: uuid.UUID) -> Payment:
        if payment := payments.get(payment_id):
            return payment
        raise ServiceError(404, "not_found", "No such payment")

    app.include_router(router)
    return app

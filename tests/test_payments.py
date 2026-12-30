import json
import uuid
from typing import Any

import httpx2
import pytest
from export_openapi import TARGET, render
from fastapi.testclient import TestClient

from payments.app import create_app
from payments.domain import DECLINE_ABOVE_MINOR, Currency, PaymentRequest, PaymentStore
from payments.runtime import RuntimeSettings


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(RuntimeSettings("payments")))


def body(**changes: Any) -> dict[str, Any]:
    return {"order_id": str(uuid.uuid4()), "amount_minor": 1500, "currency": "INR", **changes}


def pay(client: TestClient, data: dict[str, Any], key: str = "key-00000001") -> httpx2.Response:
    response: httpx2.Response = client.post(
        "/payments", json=data, headers={"Idempotency-Key": key}
    )
    return response


def test_create_then_read(client: TestClient) -> None:
    created = pay(client, body())
    assert created.status_code == 201
    assert created.json()["status"] == "authorised"
    assert client.get(f"/payments/{created.json()['id']}").json() == created.json()


@pytest.mark.parametrize(
    ("amount", "status"),
    [(DECLINE_ABOVE_MINOR, "authorised"), (DECLINE_ABOVE_MINOR + 1, "declined")],
)
def test_decline_limit(client: TestClient, amount: int, status: str) -> None:
    assert pay(client, body(amount_minor=amount)).json()["status"] == status


def test_repeating_a_key_does_not_pay_twice(client: TestClient) -> None:
    data = body()
    first, second = pay(client, data), pay(client, data)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json() == second.json()


def test_reusing_a_key_for_other_details_is_refused(client: TestClient) -> None:
    data = body()
    pay(client, data)
    refused = pay(client, {**data, "amount_minor": 1})
    assert refused.status_code == 422
    assert refused.json()["code"] == "idempotency_key_reused"


def test_different_keys_are_different_payments(client: TestClient) -> None:
    data = body()
    assert pay(client, data).json()["id"] != pay(client, data, "key-00000002").json()["id"]


@pytest.mark.parametrize(
    "bad",
    [
        {"amount_minor": 0},
        {"amount_minor": -5},
        {"amount_minor": 10.5},
        {"amount_minor": "100"},
        {"amount_minor": 100_000_001},
        {"currency": "XYZ"},
        {"order_id": "not-a-uuid"},
        {"card_number": "anything"},
    ],
)
def test_bad_input_is_refused(client: TestClient, bad: dict[str, Any]) -> None:
    assert pay(client, body(**bad)).status_code == 422


@pytest.mark.parametrize("key", ["short", "has spaces in it", "x" * 129])
def test_bad_idempotency_key_is_refused(client: TestClient, key: str) -> None:
    assert pay(client, body(), key).status_code == 422


def test_missing_idempotency_key_is_refused(client: TestClient) -> None:
    assert client.post("/payments", json=body()).status_code == 422


def test_unknown_payment(client: TestClient) -> None:
    missing = client.get(f"/payments/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"


def test_store_drops_the_oldest_when_full() -> None:
    store = PaymentStore(capacity=2)
    made = [
        store.create(
            f"key-{i}", PaymentRequest(order_id=uuid.uuid4(), amount_minor=1, currency=Currency.INR)
        )[0]
        for i in range(3)
    ]
    assert store.get(made[0].id) is None
    assert store.get(made[1].id) == made[1]
    assert store.get(made[2].id) == made[2]


def test_published_interface_is_up_to_date() -> None:
    assert TARGET.read_text(encoding="utf-8") == render(), "run: python tools/export_openapi.py"
    assert "/payments" in json.loads(render())["paths"]

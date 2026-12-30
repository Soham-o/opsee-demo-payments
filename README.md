# opsee-demo-payments

A small demo service that OP.see releases, deploys and rolls back. It handles **synthetic data only** and has no sign-in, so it must not face the internet.

| Endpoint | Purpose |
|---|---|
| `POST /payments` | Create a payment. Needs an `Idempotency-Key` header; repeating a key never pays twice |
| `GET /payments/{id}` | Read a payment |

Payments above 1,000,000 minor units are declined, so that both outcomes can be shown.

Every service also has `/healthz`, `/readyz`, `/version` and `/metrics`.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Listening port |
| `HOST` | `127.0.0.1` | Listening address; the image sets `0.0.0.0` |
| `FAULT_MODE` | `none` | **Test equipment.** `errors`, `slow` or `unhealthy` |
| `FAULT_DELAY_SECONDS` | `5` | Delay for `slow` |

An active fault is announced in the log, `/version`, a metric and a response header.

## Work on it

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
ruff format --check . && ruff check . && mypy && pytest --cov
```

`./lock.sh` rebuilds the locked dependencies and ignores releases less than seven days old.

After changing the interface, run `PYTHONPATH=src python tools/export_openapi.py` and copy `openapi.json` to `contracts/payments-openapi.json` in the orders repository.

## Limits

Data is held in memory. It is lost on restart and **not shared between replicas**, and that includes idempotency keys. Run one replica until it has shared storage.

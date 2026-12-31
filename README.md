# opsee-demo-payments

> **Part of the [OP.see platform](https://github.com/Soham-o/opsee).** OP.see decides whether a build may reach production, and keeps the proof.
>
> | Repository | Role |
> |---|---|
> | [opsee](https://github.com/Soham-o/opsee) | The control plane: checks evidence, applies the policy, asks people, deploys through Git, goes back |
> | [opsee-workflows](https://github.com/Soham-o/opsee-workflows) | The one trusted build: test, scan, publish, sign |
> | **opsee-demo-payments** (you are here) | Demo service: payments |
> | [opsee-demo-orders](https://github.com/Soham-o/opsee-demo-orders) | Demo service: orders, calls payments |
> | [opsee-gitops](https://github.com/Soham-o/opsee-gitops) | What should run in each environment. Argo CD follows it |

A small demo service that OP.see releases, deploys and rolls back. It handles **synthetic data only** and has no sign-in, so it must not face the internet.

```mermaid
flowchart LR
    code["This repository<br/>merge to main"] --> build["opsee-workflows<br/>test, scan, sign"] --> image["Signed image<br/>on GHCR"] --> opsee{"OP.see<br/>policy and approval"}
    opsee -- "digest" --> gitops["opsee-gitops"] --> cluster["Argo CD<br/>dev, staging, prod-sim"]
```

At run time, `orders` calls `payments` over HTTP and nothing else.

| Endpoint | Purpose |
|---|---|
| `POST /payments` | Create a payment. Needs an `Idempotency-Key` header; repeating a key never pays twice |
| `GET /payments/{id}` | Read a payment |

Payments above 1,000,000 minor units are declined, so that both outcomes can be shown.

Every service also has `/healthz`, `/readyz`, `/version` and `/metrics`.

## What this repository proves

- **No double payment.** Repeating a request with the same key returns the first result; reusing the key for other details is refused.
- **The interface cannot drift silently.** A test compares the code with the published `openapi.json`, which `orders` uses as its contract.
- **Hard limits.** The image runs without root and read-only, with 96 MB of memory.
- **Failure on demand.** Errors, slowness and bad health can be switched on, so that OP.see's checks can be tested.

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

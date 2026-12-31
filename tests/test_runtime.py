"""Checks for the operational behaviour every demo service shares."""

import json

import pytest
from fastapi.testclient import TestClient

from payments.app import create_app
from payments.runtime import FaultMode, RuntimeSettings


def client(mode: FaultMode = FaultMode.NONE, delay: float = 0) -> TestClient:
    settings = RuntimeSettings(
        "payments", version="1.2.3", commit="abc", fault_mode=mode, fault_delay_seconds=delay
    )
    return TestClient(create_app(settings), raise_server_exceptions=False)


def test_health_version_and_no_fault_header_by_default() -> None:
    c = client()
    assert c.get("/healthz").json() == {"status": "ok"}
    assert c.get("/readyz").status_code == 200
    version = c.get("/version")
    assert version.json() == {
        "service": "payments",
        "version": "1.2.3",
        "commit": "abc",
        "fault_mode": "none",
    }
    assert "X-Opsee-Fault-Mode" not in version.headers


def test_unhealthy_mode_fails_health_and_says_so() -> None:
    c = client(FaultMode.UNHEALTHY)
    for path in ("/healthz", "/readyz"):
        response = c.get(path)
        assert response.status_code == 503
        assert response.headers["X-Opsee-Fault-Mode"] == "unhealthy"


def test_errors_mode_breaks_business_routes_but_not_health() -> None:
    c = client(FaultMode.ERRORS)
    failed = c.get("/payments/00000000-0000-0000-0000-000000000001")
    assert failed.status_code == 500
    assert failed.json()["code"] == "injected_fault"
    assert c.get("/healthz").status_code == 200
    assert "app_fault_injection_enabled 1.0" in c.get("/metrics").text


def test_slow_mode_delays_business_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr("payments.runtime.asyncio.sleep", fake_sleep)
    c = client(FaultMode.SLOW, delay=7)
    c.get("/payments/00000000-0000-0000-0000-000000000001")
    c.get("/healthz")
    assert waited == [7]


@pytest.mark.parametrize(
    "env",
    [{"FAULT_MODE": "chaos"}, {"FAULT_DELAY_SECONDS": "61"}, {"FAULT_DELAY_SECONDS": "-1"}],
)
def test_bad_fault_settings_stop_the_service(env: dict[str, str]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        RuntimeSettings.from_env("payments", env)


def test_settings_come_from_the_environment() -> None:
    env = {"APP_VERSION": "9", "APP_COMMIT": "f00", "FAULT_MODE": "slow"}
    settings = RuntimeSettings.from_env("payments", env)
    assert (settings.version, settings.commit) == ("9", "f00")
    assert settings.fault_mode is FaultMode.SLOW
    assert RuntimeSettings.from_env("payments", {}).fault_mode is FaultMode.NONE


def test_correlation_id_is_kept_when_safe_and_replaced_when_not() -> None:
    c = client()
    kept = c.get("/version", headers={"X-Correlation-ID": "release-42"})
    assert kept.headers["X-Correlation-ID"] == "release-42"
    replaced = c.get("/version", headers={"X-Correlation-ID": 'x"} forged'})
    assert len(replaced.headers["X-Correlation-ID"]) == 36


def test_metrics_include_the_memory_of_the_process() -> None:
    lines = client().get("/metrics").text.splitlines()
    value = next(x.split()[1] for x in lines if x.startswith("process_resident_memory_bytes "))
    assert float(value) > 0


def test_metrics_use_route_templates_not_ids() -> None:
    c = client()
    for i in range(3):
        c.get(f"/payments/00000000-0000-0000-0000-00000000000{i}")
    c.get("/no/such/page")
    text = c.get("/metrics").text
    assert '{method="GET",route="/payments/{payment_id}",status="404"} 3.0' in text
    assert 'route="unmatched"' in text
    assert "00000000-0000" not in text


def test_logs_are_json_and_carry_the_correlation_id(capsys: pytest.CaptureFixture[str]) -> None:
    client().get("/version", headers={"X-Correlation-ID": "abc-1"})
    entry = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert entry["event"] == "request.completed"
    assert entry["correlation_id"] == "abc-1"
    assert (entry["route"], entry["status"]) == ("/version", 200)


def test_unexpected_errors_are_logged_but_not_shown(capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app(RuntimeSettings("payments"))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("internal detail")

    response = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "internal detail" not in response.text
    assert "internal detail" in capsys.readouterr().out


def test_startup_warns_when_a_fault_is_enabled(capsys: pytest.CaptureFixture[str]) -> None:
    with client(FaultMode.ERRORS):
        pass
    events = [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()]
    assert events[:2] == ["service.started", "fault_injection.enabled"]

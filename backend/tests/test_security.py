from dataclasses import replace

import httpx
import pytest

import routers.auth
import services.telegram_service as telegram_service


def _forgot(client, email):
    return client.post("/api/auth/forgot-password", json={"email": email})


def test_forgot_password_never_reveals_a_code_by_default(client, new_user):
    email, _ = new_user()
    res = _forgot(client, email)
    assert res.status_code == 503
    assert "dev_reset_code" not in res.json()


def test_forgot_password_answers_the_same_for_unknown_emails(client, new_user):
    email, _ = new_user()
    known, unknown = _forgot(client, email), _forgot(client, "tidak-ada@toko.id")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())


def test_local_reset_flow_still_works_when_switched_on(client, new_user, monkeypatch):
    monkeypatch.setattr(
        routers.auth, "settings", replace(routers.auth.settings, allow_dev_reset_token=True)
    )
    email, _ = new_user()
    code = _forgot(client, email).json()["dev_reset_code"]
    res = client.post(
        "/api/auth/reset-password",
        json={"email": email, "reset_code": code, "new_password": "passwordbaru"},
    )
    assert res.status_code == 200
    login = client.post("/api/auth/login", json={"email": email, "password": "passwordbaru"})
    assert login.status_code == 200


def test_password_guessing_is_limited_even_when_the_ip_is_faked(client, new_user):
    email, _ = new_user()
    codes = [
        client.post(
            "/api/auth/login",
            json={"email": email, "password": "salah"},
            headers={"X-Forwarded-For": f"10.0.0.{i}"},
        ).status_code
        for i in range(21)
    ]
    assert codes[0] == 401
    assert codes[-1] == 429


def test_successful_demo_logins_do_not_lock_the_shared_account(client):
    for i in range(25):
        res = client.post(
            "/api/auth/login",
            json={"email": "demo@babari.id", "password": "demo123"},
            headers={"X-Forwarded-For": f"10.0.1.{i}"},
        )
        assert res.status_code == 200


def test_demo_account_qris_cannot_be_replaced(client, demo_headers):
    res = client.patch(
        "/api/auth/qris",
        json={"qris_image_url": "https://example.com/palsu.png"},
        headers=demo_headers,
    )
    assert res.status_code == 403


def test_own_store_qris_can_be_replaced(client, new_user):
    _, headers = new_user()
    res = client.patch(
        "/api/auth/qris", json={"qris_image_url": "https://example.com/q.png"}, headers=headers
    )
    assert res.status_code == 200


def test_agent_runs_are_limited_per_store(client, demo_headers):
    codes = [
        client.post("/api/agent/run", json={}, headers=demo_headers).status_code
        for _ in range(11)
    ]
    assert codes == [200] * 10 + [429]


def test_ai_import_is_limited_per_store(client, demo_headers):
    codes = [
        client.post(
            "/api/ingest/chat-parser", json={"text": "Kopi 45rb"}, headers=demo_headers
        ).status_code
        for _ in range(21)
    ]
    assert codes == [200] * 20 + [429]


def test_oversized_upload_is_rejected(client, demo_headers):
    res = client.post(
        "/api/ingest/csv",
        files={"file": ("a.csv", b"a" * (5 * 1024 * 1024 + 1))},
        headers=demo_headers,
    )
    assert res.status_code == 413


@pytest.fixture
def telegram_configured(monkeypatch):
    monkeypatch.setattr(
        telegram_service,
        "settings",
        replace(
            telegram_service.settings, telegram_bot_token="123:SECRET", telegram_chat_id="998877"
        ),
    )


def _fake_telegram(monkeypatch, handler):
    real_client = httpx.Client
    monkeypatch.setattr(
        telegram_service.httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )


def test_telegram_result_hides_the_owners_chat(monkeypatch, telegram_configured):
    _fake_telegram(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={
                "ok": True,
                "result": {
                    "message_id": 7,
                    "from": {"username": "babari_bot"},
                    "chat": {"id": 998877, "username": "owner_pribadi"},
                },
            },
        ),
    )
    result = telegram_service.send_rfq_message("halo", "Toko", 1)
    assert result["ok"] is True
    assert result["message_id"] == 7
    assert "998877" not in str(result)
    assert "owner_pribadi" not in str(result)


def test_telegram_failure_does_not_leak_the_bot_token(monkeypatch, telegram_configured):
    def boom(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    _fake_telegram(monkeypatch, boom)
    result = telegram_service.send_rfq_message("halo", "Toko", 1)
    assert result["ok"] is False
    assert "SECRET" not in str(result)


def test_approval_works_for_stores_with_very_long_names(client, new_user):
    """Postgres enforces column lengths that SQLite silently ignores."""
    _, headers = new_user(store_name="T" * 160, name="N" * 120)
    client.post("/api/simulate/reset-demo", headers=headers)
    run = client.post("/api/agent/run", json={}, headers=headers).json()
    res = client.post(
        f"/api/approvals/{run['pending_approval']['id']}/approve", json={}, headers=headers
    )
    assert res.status_code == 200, res.text
    for log in res.json()["audit_logs"]:
        assert len(log["approver_name"]) <= 120
        assert len(log["trigger_source"]) <= 255

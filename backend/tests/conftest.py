"""Point the app at a throwaway database before any backend module is imported."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or (
    f"sqlite:///{tempfile.mkdtemp(prefix='babari-test-')}/test.db"
)
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256"
os.environ["GEMINI_API_KEY"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""
os.environ["ALLOW_DEV_RESET_TOKEN"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

import main
from auth import auth_rate_limiter


@pytest.fixture
def client():
    auth_rate_limiter.reset()
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture
def demo_headers(client):
    res = client.post(
        "/api/auth/login", json={"email": "demo@babari.id", "password": "demo123"}
    )
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture
def new_user(client):
    """Register a fresh store and return (email, auth headers)."""
    import uuid

    def _register(**overrides):
        email = f"{uuid.uuid4().hex[:12]}@toko.id"
        body = {"email": email, "password": "rahasia1", "store_name": "Toko Uji", **overrides}
        res = client.post("/api/auth/register", json=body)
        assert res.status_code == 201, res.text
        return email, {"Authorization": f"Bearer {res.json()['access_token']}"}

    return _register

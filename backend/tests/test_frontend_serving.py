import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from frontend_static import mount_frontend


@pytest.fixture
def web(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>babari</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("rahasia")
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    mount_frontend(app, dist)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/login", "/storefront"])
def test_page_urls_open_the_web_app(web, path):
    res = web.get(path)
    assert res.status_code == 200
    assert "babari" in res.text


def test_built_files_are_served(web):
    assert web.get("/assets/app.js").text == "console.log(1)"


def test_api_still_answers(web):
    assert web.get("/api/health").json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/api/tidak-ada", "/assets/hilang.js"])
def test_missing_api_and_files_are_not_replaced_by_the_page(web, path):
    assert web.get(path).status_code == 404


def test_files_outside_the_build_are_not_reachable(web):
    assert "rahasia" not in web.get("/%2e%2e/secret.txt").text


def test_missing_build_leaves_the_app_untouched(tmp_path):
    assert mount_frontend(FastAPI(), tmp_path / "none") is False


def test_responses_carry_basic_security_headers(client):
    headers = client.get("/api/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"

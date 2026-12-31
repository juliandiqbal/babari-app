import pytest

from config import load_settings

STRONG_SECRET = "x" * 40


def test_reset_code_is_hidden_when_nothing_is_configured():
    assert load_settings({}).allow_dev_reset_token is False


def test_reset_code_can_be_shown_on_a_local_machine():
    assert load_settings({"ALLOW_DEV_RESET_TOKEN": "true"}).allow_dev_reset_token is True


def test_reset_code_stays_hidden_in_production_even_if_switched_on():
    settings = load_settings(
        {"APP_ENV": "production", "JWT_SECRET": STRONG_SECRET, "ALLOW_DEV_RESET_TOKEN": "true"}
    )
    assert settings.allow_dev_reset_token is False


@pytest.mark.parametrize("secret", ["", "short", "change-me-to-a-long-random-string"])
def test_production_refuses_a_missing_or_guessable_jwt_secret(secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        load_settings({"APP_ENV": "production", "JWT_SECRET": secret})


def test_cors_defaults_to_the_local_frontend():
    assert "http://localhost:5173" in load_settings({}).cors_origins


def test_cors_origins_come_from_the_environment():
    settings = load_settings({"CORS_ORIGINS": "https://babari.example/, https://b.example"})
    assert settings.cors_origins == ("https://babari.example", "https://b.example")


@pytest.mark.parametrize("scheme", ["postgres", "postgresql"])
def test_hosted_postgres_urls_use_the_installed_driver(scheme):
    settings = load_settings({"DATABASE_URL": f"{scheme}://u:p@host/db?sslmode=require"})
    assert settings.database_url == "postgresql+psycopg://u:p@host/db?sslmode=require"


def test_blank_database_url_falls_back_to_sqlite():
    assert load_settings({"DATABASE_URL": ""}).database_url.startswith("sqlite:///")

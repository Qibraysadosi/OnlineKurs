"""Production safety: demo seed guard, admin bootstrap, serving the built frontend."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import create_admin as create_admin_cli
from app.db import seed as seed_module
from app.db.create_admin import create_admin
from app.main import create_app
from app.models import Category, User, UserRole
from tests.conftest import create_user


def test_demo_seed_refuses_to_run_in_production(
    db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert seed_module.main([]) == 1
    assert "create_admin" in capsys.readouterr().err
    assert db.query(User).count() == 0


def test_create_admin_creates_admin_and_default_categories(client: TestClient, db: Session) -> None:
    user, created, added = create_admin(db, " Boss@Example.UZ ", "Bosh admin", "Kuchli-Parol-1")
    assert created and user.role == UserRole.admin and user.email == "boss@example.uz"
    assert added == len(seed_module.CATEGORIES) == db.query(Category).count()

    response = client.post(
        "/api/auth/login", json={"email": "boss@example.uz", "password": "Kuchli-Parol-1"}
    )
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"


def test_create_admin_promotes_existing_user_without_duplicating_categories(
    client: TestClient, db: Session
) -> None:
    create_admin(db, "first@test.uz", "Birinchi", "Kuchli-Parol-1")
    existing = create_user(db, "teacher@test.uz", UserRole.teacher)
    user, created, added = create_admin(db, existing.email, "X", "Yangi-Parol-2")
    assert not created and added == 0
    assert user.id == existing.id and user.role == UserRole.admin
    assert db.query(Category).count() == len(seed_module.CATEGORIES)
    response = client.post(
        "/api/auth/login", json={"email": "teacher@test.uz", "password": "Yangi-Parol-2"}
    )
    assert response.status_code == 200


def test_create_admin_command_validates_input(
    db: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "123")
    assert create_admin_cli.main(["--email", "cli@test.uz"]) == 1
    assert "kamida 8" in capsys.readouterr().err

    monkeypatch.setenv("ADMIN_PASSWORD", "Kuchli-Parol-1")
    assert create_admin_cli.main(["--email", "not-an-email"]) == 1

    assert create_admin_cli.main(["--email", "cli@test.uz", "--name", "CLI Admin",
                                  "--no-categories"]) == 0
    assert "yaratildi" in capsys.readouterr().out
    db.expire_all()
    admin = db.query(User).filter_by(email="cli@test.uz").one()
    assert admin.role == UserRole.admin and admin.full_name == "CLI Admin"
    assert db.query(Category).count() == 0


def test_production_startup_warns_about_demo_accounts(
    db: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    create_user(db, seed_module.ADMIN_EMAIL, UserRole.admin)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "PAYMENTS_TEST_MODE", None)
    with caplog.at_level(logging.WARNING, logger="onlinekurs"):
        with TestClient(create_app()):
            pass
    assert "Demo accounts" in caplog.text
    assert seed_module.ADMIN_EMAIL in caplog.text
    assert "PAYMENTS_TEST_MODE" not in caplog.text


@pytest.fixture()
def frontend_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>OnlineKurs</title>", encoding="utf-8")
    (dist / "assets" / "app-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    return dist


def test_built_frontend_is_served_with_spa_fallback(
    frontend_dist: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "FRONTEND_DIST", frontend_dist)
    with TestClient(create_app()) as client:
        for path in ("/", "/courses/python-asoslari", "/learn/kurs?lesson=3", "/admin/payments"):
            response = client.get(path)
            assert response.status_code == 200, path
            assert "OnlineKurs" in response.text
            assert response.headers["cache-control"] == "no-cache"

        asset = client.get("/assets/app-abc123.js")
        assert asset.status_code == 200
        assert "immutable" in asset.headers["cache-control"]
        assert client.get("/favicon.svg").status_code == 200

        # Real 404s: missing files, unknown API routes and uploads are never answered with HTML.
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/robots.txt").status_code == 404
        unknown_api = client.get("/api/does-not-exist")
        assert unknown_api.status_code == 404
        assert unknown_api.headers["content-type"].startswith("application/json")
        assert client.get("/uploads/avatars/nope.png").status_code == 404

        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/payments/providers").status_code == 200


def test_frontend_dist_without_index_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "FRONTEND_DIST", tmp_path)
    with TestClient(create_app()) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/health").status_code == 200

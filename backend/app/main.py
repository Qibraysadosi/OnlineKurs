"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

from app.api.router import api_router
from app.core.config import settings
from app.db.base import Base
from app.db.seed import DEMO_EMAILS
from app.db.session import SessionLocal, engine
from app.models import User
from app.services.storage import ensure_upload_dirs

logger = logging.getLogger("onlinekurs")

VALIDATION_MESSAGES: dict[str, str] = {
    "missing": "majburiy maydon",
    "string_too_short": "juda qisqa",
    "string_too_long": "juda uzun",
    "too_short": "juda kam element",
    "too_long": "juda ko'p element",
    "value_error": "noto'g'ri qiymat",
    "greater_than_equal": "juda kichik qiymat",
    "less_than_equal": "juda katta qiymat",
    "int_parsing": "butun son bo'lishi kerak",
    "bool_parsing": "true yoki false bo'lishi kerak",
    "enum": "ruxsat etilgan qiymatlardan biri bo'lishi kerak",
    "literal_error": "ruxsat etilgan qiymatlardan biri bo'lishi kerak",
    "json_invalid": "JSON noto'g'ri",
}


def _field_errors(errors: list[dict]) -> list[tuple[str, str]]:
    """(field, Uzbek message) pairs for each validation error."""
    described: list[tuple[str, str]] = []
    for error in errors:
        location = [
            str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")
        ]
        field = ".".join(location) or "so'rov"
        message = VALIDATION_MESSAGES.get(error.get("type", ""), "noto'g'ri qiymat")
        custom = error.get("ctx", {}).get("error")
        if error.get("type") == "value_error" and isinstance(custom, ValueError) and str(custom):
            message = str(custom)  # our own validators already speak Uzbek
        described.append((field, message))
    return described


async def validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    field_errors = _field_errors(exc.errors())
    detail = (
        "; ".join(f"{field}: {message}" for field, message in field_errors)
        or "Ma'lumotlar noto'g'ri"
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": detail,
            "errors": [{"field": field, "message": message} for field, message in field_errors],
        },
    )


class SPAStaticFiles(StaticFiles):
    """The built React app. Client-side routes (e.g. /courses/python) get index.html so a page
    reload works; /api and /uploads paths and missing asset files stay real 404s."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        serve_index = False
        try:
            response = await super().get_response(path, scope)
            if response.status_code == 404 and _is_client_route(path):
                serve_index = True
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or not _is_client_route(path):
                raise
            serve_index = True
        if serve_index or path in ("", ".", "index.html"):
            response = await super().get_response("index.html", scope)
            response.headers["Cache-Control"] = "no-cache"
        elif path.startswith("assets/"):
            # Vite fingerprints everything under assets/, so it never changes.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _is_client_route(path: str) -> bool:
    first, _, _ = path.partition("/")
    last = path.rsplit("/", 1)[-1]
    return first not in ("api", "uploads", "assets") and "." not in last


def _warn_about_demo_accounts() -> None:
    with SessionLocal() as db:
        found = db.execute(select(User.email).where(User.email.in_(DEMO_EMAILS))).scalars().all()
    if found:
        logger.warning(
            "Demo accounts with a publicly known password exist: %s. "
            "Delete them or change their passwords.",
            ", ".join(found),
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if settings.is_insecure_secret:
        if not settings.is_development:
            raise RuntimeError(
                "SECRET_KEY is a known placeholder or too short; "
                "set a random SECRET_KEY of at least 32 characters in production"
            )
        logger.warning(
            "SECRET_KEY is an insecure development value; set SECRET_KEY in production"
        )
    Base.metadata.create_all(bind=engine)
    ensure_upload_dirs()
    if not settings.is_development:
        _warn_about_demo_accounts()
        if settings.payments_test_mode:
            logger.warning("PAYMENTS_TEST_MODE is on: courses can be bought without paying")
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="ONLINEKURS API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.is_development else None,
        redoc_url="/redoc" if settings.is_development else None,
        openapi_url="/openapi.json" if settings.is_development else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.include_router(api_router)
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(settings.UPLOAD_DIR)), name="uploads")
    if settings.FRONTEND_DIST is not None:
        if (settings.FRONTEND_DIST / "index.html").is_file():
            # Last: every route above wins; the React app gets whatever is left.
            app.mount(
                "/",
                SPAStaticFiles(directory=str(settings.FRONTEND_DIST), html=True),
                name="frontend",
            )
        else:
            logger.warning(
                "FRONTEND_DIST=%s has no index.html; the frontend is not served",
                settings.FRONTEND_DIST,
            )
    return app


app = create_app()

"""FastAPI application entrypoint with auth/eval endpoints and mounted MCP server."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import database
from app.auth import create_isolated_user, get_current_user, serialize_user
from app.database import Base, get_db
from app.guardrails import GuardrailViolation
from app.mcp_server import create_mcp_app, mcp
from app.models import User
from app.services import ServiceError


class EvalTokenRequest(BaseModel):
    """Request schema for provisioning an isolated eval user and Bearer token."""

    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(..., min_length=1, max_length=120)
    budget: int | None = Field(default=None, ge=0)


class EvalTokenResponse(BaseModel):
    """Response schema returning the raw Bearer token once and created user_id."""

    token: str
    user_id: str


# Initialize the Streamable HTTP ASGI sub-app before lifespan accesses session_manager.
mcp_http_app = create_mcp_app()


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
    """Ensure DB tables exist and manage the MCP Streamable HTTP session manager lifecycle."""
    Base.metadata.create_all(bind=database.engine)
    # StreamableHTTPSessionManager.run() is single-use per instance; recreate if app restarts (e.g., tests).
    if getattr(mcp.session_manager, "_has_started", False):
        fresh_mcp_app = create_mcp_app()
        for route in fastapi_app.routes:
            if getattr(route, "path", None) == "/mcp":
                route.app = fresh_mcp_app  # type: ignore[attr-defined]
                break
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie API",
    version="0.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def _normalize_mcp_path(request: Request, call_next):
    """Allow both /mcp and /mcp/ without forcing a 307 redirect on POST requests."""
    if request.scope.get("path") == "/mcp":
        request.scope["path"] = "/mcp/"
    return await call_next(request)


@app.exception_handler(GuardrailViolation)
async def _handle_guardrail_error(
    _request: Request, exc: GuardrailViolation
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.code, "message": exc.message, "details": exc.details},
    )


@app.exception_handler(ServiceError)
async def _handle_service_error(
    _request: Request, exc: ServiceError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.code, "message": exc.message, "details": exc.details},
    )


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Liveness and database connectivity check."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@app.get("/api/me")
def api_me(current_user: User = Depends(get_current_user)) -> dict:
    """Return the authenticated user's isolated profile."""
    return serialize_user(current_user)


@app.post(
    "/api/eval/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def api_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    """Create an isolated user profile and return its opaque Bearer token."""
    try:
        user, raw_token = create_isolated_user(
            db,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city,
            budget=payload.budget,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return EvalTokenResponse(token=raw_token, user_id=user.id)


# Mount the Streamable HTTP MCP server at /mcp.
app.mount("/mcp", mcp_http_app)

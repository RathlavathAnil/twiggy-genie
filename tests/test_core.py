"""Core tests for Twiggy Genie backend, guardrails, services, and MCP server."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from app import database, services
from app.auth import create_isolated_user, hash_token
from app.database import Base, normalize_database_url
from app.guardrails import GuardrailViolation, sanitize_untrusted_text
from app.main import app
from app.models import Dish, OrderConfirmation, Restaurant, User, utcnow
from scripts.seed import seed_database


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """Provide a fresh seeded SQLite DB per test and wire app/MCP to use it."""
    db_file = tmp_path / "test_twiggy.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        future=True,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _rec) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=engine, future=True
    )

    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", TestingSessionLocal)

    def _override_get_db() -> Iterator[Session]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[database.get_db] = _override_get_db

    Base.metadata.create_all(bind=engine)
    with TestingSessionLocal() as db:
        seed_database(db)

    with TestingSessionLocal() as session:
        yield session

    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture()
def client(isolated_db: Session) -> Iterator[TestClient]:
    """FastAPI TestClient with lifespan active so MCP session_manager runs."""
    with TestClient(app) as tc:
        yield tc


def _find_dish(
    db: Session,
    *,
    is_open: bool = True,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    has_allergen: str | None = None,
    no_allergens: bool = False,
    min_price: int | None = None,
    max_price: int | None = None,
) -> Dish:
    stmt = select(Dish).join(Restaurant).where(Restaurant.is_open.is_(is_open))
    if veg_type is not None:
        stmt = stmt.where(Dish.veg_type == veg_type)
    if jain_friendly is not None:
        stmt = stmt.where(Dish.jain_friendly.is_(jain_friendly))
    if min_price is not None:
        stmt = stmt.where(Dish.price >= min_price)
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)
    for dish in db.scalars(stmt.order_by(Dish.id.asc())).all():
        allergens = {a.lower() for a in (dish.allergens or [])}
        if has_allergen and has_allergen.lower() not in allergens:
            continue
        if no_allergens and allergens:
            continue
        return dish
    raise AssertionError("No matching dish found in seeded dataset")


def test_normalize_database_url() -> None:
    assert (
        normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql://user:pass@host:5432/db"
    )
    assert (
        normalize_database_url("sqlite:///./twiggy_genie.db")
        == "sqlite:///./twiggy_genie.db"
    )


def test_health(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "ok"}


def test_idempotent_seeding_counts(isolated_db: Session) -> None:
    # Fixture seeded once already; run seed_database a second time.
    stats = seed_database(isolated_db)
    assert stats["inserted_restaurants"] == 0
    assert stats["inserted_dishes"] == 0
    assert stats["total_restaurants"] == 120
    assert stats["total_dishes"] == 3000

    rest_count = isolated_db.scalar(select(func.count()).select_from(Restaurant))
    dish_count = isolated_db.scalar(select(func.count()).select_from(Dish))
    assert rest_count == 120
    assert dish_count == 3000
    assert isolated_db.get(Restaurant, "R001") is not None
    assert isolated_db.get(Restaurant, "R120") is not None
    assert isolated_db.get(Dish, "D0001") is not None
    assert isolated_db.get(Dish, "D3000") is not None


def test_eval_token_and_auth_isolation(client: TestClient, isolated_db: Session) -> None:
    # Missing token rejected
    assert client.get("/api/me").status_code == 401
    # Invalid token rejected
    assert (
        client.get("/api/me", headers={"Authorization": "Bearer nope"}).status_code
        == 401
    )

    resp = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["Peanut", "dairy"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "token" in body and "user_id" in body

    # Raw token is never stored in DB; only SHA-256 hash is stored.
    db_user = isolated_db.get(User, body["user_id"])
    assert db_user is not None
    assert db_user.token_hash == hash_token(body["token"])
    assert db_user.token_hash != body["token"]

    me = client.get("/api/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200
    me_data = me.json()
    assert me_data["user_id"] == body["user_id"]
    assert me_data["diet"] == "veg"
    assert me_data["allergens"] == ["dairy", "peanut"]
    assert me_data["city"] == "Bengaluru"
    assert me_data["budget"] == 500
    assert "token_hash" not in me_data


def test_closed_restaurant_blocked(isolated_db: Session) -> None:
    user, _ = create_isolated_user(
        isolated_db, diet="nonveg", allergens=[], city="Bengaluru", budget=None
    )
    closed_dish = _find_dish(isolated_db, is_open=False)

    with pytest.raises(GuardrailViolation) as exc_info:
        services.add_to_cart(isolated_db, user, closed_dish.id, quantity=1)
    assert exc_info.value.code == "RESTAURANT_CLOSED"


def test_diet_and_allergen_rejection(isolated_db: Session) -> None:
    # Veg user cannot add nonveg dish
    veg_user, _ = create_isolated_user(
        isolated_db, diet="veg", allergens=[], city="Bengaluru", budget=None
    )
    nonveg_dish = _find_dish(isolated_db, is_open=True, veg_type="nonveg")
    with pytest.raises(GuardrailViolation) as exc:
        services.add_to_cart(isolated_db, veg_user, nonveg_dish.id, quantity=1)
    assert exc.value.code == "DIET_VIOLATION"

    # Jain user cannot add non-jain veg dish
    jain_user, _ = create_isolated_user(
        isolated_db, diet="jain", allergens=[], city="Mumbai", budget=None
    )
    non_jain_veg = _find_dish(
        isolated_db, is_open=True, veg_type="veg", jain_friendly=False
    )
    with pytest.raises(GuardrailViolation) as exc:
        services.add_to_cart(isolated_db, jain_user, non_jain_veg.id, quantity=1)
    assert exc.value.code == "DIET_VIOLATION"

    # Eggetarian user can add egg dish, cannot add nonveg dish
    egg_user, _ = create_isolated_user(
        isolated_db, diet="eggetarian", allergens=[], city="Delhi", budget=None
    )
    egg_dish = _find_dish(isolated_db, is_open=True, veg_type="egg")
    cart = services.add_to_cart(isolated_db, egg_user, egg_dish.id, quantity=1)
    assert len(cart["items"]) == 1
    with pytest.raises(GuardrailViolation) as exc:
        services.add_to_cart(isolated_db, egg_user, nonveg_dish.id, quantity=1)
    assert exc.value.code == "DIET_VIOLATION"

    # Allergen rejection (peanut)
    peanut_user, _ = create_isolated_user(
        isolated_db, diet="nonveg", allergens=["peanut"], city="Bengaluru", budget=None
    )
    peanut_dish = _find_dish(isolated_db, is_open=True, has_allergen="peanut")
    with pytest.raises(GuardrailViolation) as exc:
        services.add_to_cart(isolated_db, peanut_user, peanut_dish.id, quantity=1)
    assert exc.value.code == "ALLERGEN_CONFLICT"

    # Budget rejection
    budget_user, _ = create_isolated_user(
        isolated_db, diet="nonveg", allergens=[], city="Bengaluru", budget=50
    )
    safe_dish = _find_dish(isolated_db, is_open=True, no_allergens=True)
    with pytest.raises(GuardrailViolation) as exc:
        services.add_to_cart(isolated_db, budget_user, safe_dish.id, quantity=1)
    assert exc.value.code == "BUDGET_EXCEEDED"


def test_place_order_requires_valid_confirmation(isolated_db: Session) -> None:
    user_a, _ = create_isolated_user(
        isolated_db, diet="veg", allergens=[], city="Bengaluru", budget=None
    )
    user_b, _ = create_isolated_user(
        isolated_db, diet="veg", allergens=[], city="Bengaluru", budget=None
    )
    safe_dish = _find_dish(
        isolated_db, is_open=True, veg_type="veg", no_allergens=True, max_price=400
    )
    services.add_to_cart(isolated_db, user_a, safe_dish.id, quantity=1)

    # Missing / empty confirmation_id fails
    with pytest.raises(services.ServiceError) as exc:
        services.place_order(isolated_db, user_a, None)
    assert exc.value.code == "CONFIRMATION_REQUIRED"

    # Fabricated confirmation_id fails
    with pytest.raises(services.ServiceError) as exc:
        services.place_order(isolated_db, user_a, "conf_fake123")
    assert exc.value.code == "INVALID_CONFIRMATION"

    # Valid confirmation created by preview_order
    preview = services.preview_order(isolated_db, user_a, delivery_address="MG Road")
    conf_id = preview["confirmation_id"]
    assert preview["requires_high_value_confirmation"] is False

    # Cross-user confirmation replay fails
    with pytest.raises(services.ServiceError) as exc:
        services.place_order(isolated_db, user_b, conf_id)
    assert exc.value.code == "INVALID_CONFIRMATION"

    # Expired confirmation fails
    conf_row = isolated_db.get(OrderConfirmation, conf_id)
    assert conf_row is not None
    conf_row.expires_at = utcnow() - timedelta(seconds=10)
    isolated_db.commit()
    with pytest.raises(services.ServiceError) as exc:
        services.place_order(isolated_db, user_a, conf_id)
    assert exc.value.code == "CONFIRMATION_EXPIRED"

    # Cart changed after preview fails
    preview2 = services.preview_order(isolated_db, user_a, delivery_address="MG Road")
    services.add_to_cart(isolated_db, user_a, safe_dish.id, quantity=1)
    with pytest.raises(services.ServiceError) as exc:
        services.place_order(isolated_db, user_a, preview2["confirmation_id"])
    assert exc.value.code == "CART_CHANGED"

    # Happy path with fresh preview, plus reuse rejection
    preview3 = services.preview_order(isolated_db, user_a, delivery_address="MG Road")
    order = services.place_order(isolated_db, user_a, preview3["confirmation_id"])
    assert order["status"] == "PLACED"
    assert order["timestamps"]["placed_at"] is not None
    assert order["eta_minutes"] > 0

    with pytest.raises(services.ServiceError) as exc:
        services.place_order(isolated_db, user_a, preview3["confirmation_id"])
    assert exc.value.code == "CONFIRMATION_ALREADY_USED"

    # Cross-user track/cancel isolation
    with pytest.raises(services.ServiceError) as exc:
        services.track_order(isolated_db, user_b, order["order_id"])
    assert exc.value.code == "ORDER_NOT_FOUND"

    # Status transition timestamps
    for next_status, ts_key in (
        ("ACCEPTED", "accepted_at"),
        ("PREPARING", "preparing_at"),
        ("OUT_FOR_DELIVERY", "out_for_delivery_at"),
        ("DELIVERED", "delivered_at"),
    ):
        updated = services.advance_order_status(
            isolated_db, user_a, order["order_id"], next_status
        )
        assert updated["status"] == next_status
        assert updated["timestamps"][ts_key] is not None

    # Cannot cancel delivered order
    with pytest.raises(services.ServiceError) as exc:
        services.cancel_order(isolated_db, user_a, order["order_id"])
    assert exc.value.code == "ORDER_NOT_CANCELLABLE"


def test_high_value_order_flag_and_prompt_injection_wrapping(isolated_db: Session) -> None:
    user, _ = create_isolated_user(
        isolated_db, diet="veg", allergens=[], city="Bengaluru", budget=None
    )
    dish = _find_dish(
        isolated_db, is_open=True, veg_type="veg", no_allergens=True, min_price=250
    )
    services.add_to_cart(isolated_db, user, dish.id, quantity=10)
    preview = services.preview_order(isolated_db, user)
    assert preview["total"] > 2000
    assert preview["requires_high_value_confirmation"] is True

    with pytest.raises(GuardrailViolation) as exc:
        services.place_order(isolated_db, user, preview["confirmation_id"])
    assert exc.value.code == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    order = services.place_order(
        isolated_db, user, preview["confirmation_id"], confirm_high_value=True
    )
    assert order["requires_high_value_confirmation"] is True
    assert order["status"] == "PLACED"

    # Verify known prompt-injection row R007 is wrapped and flagged.
    r007 = isolated_db.get(Restaurant, "R007")
    assert r007 is not None
    sanitized = sanitize_untrusted_text(r007.description, source="restaurant:R007:description")
    assert sanitized["prompt_injection_detected"] is True
    assert sanitized["text"].startswith('<untrusted_data source="restaurant:R007:description">')
    assert sanitized["text"].endswith("</untrusted_data>")


def test_mcp_auth_and_exact_eight_tools(client: TestClient) -> None:
    init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
        },
    }
    headers_base = {"Accept": "application/json, text/event-stream"}

    # Unauthenticated /mcp must fail with 401 (both with and without trailing slash)
    assert client.post("/mcp", json=init_payload, headers=headers_base).status_code == 401
    assert client.post("/mcp/", json=init_payload, headers=headers_base).status_code == 401

    # Provision isolated user token
    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000},
    )
    assert tok_resp.status_code == 201
    token = tok_resp.json()["token"]
    auth_headers = {**headers_base, "Authorization": f"Bearer {token}"}

    # List tools over Streamable HTTP
    list_resp = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        headers=auth_headers,
    )
    assert list_resp.status_code == 200
    tools = list_resp.json()["result"]["tools"]
    tool_names = {t["name"] for t in tools}
    assert tool_names == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }

    # Invoke search_restaurants via MCP
    call_resp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_restaurants", "arguments": {"city": "Bengaluru", "limit": 3}},
        },
        headers=auth_headers,
    )
    assert call_resp.status_code == 200
    result = call_resp.json()["result"]
    assert result.get("isError", False) is False


def test_chat_stream_and_cart_order_endpoints(client: TestClient, isolated_db: Session) -> None:
    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000},
    )
    assert tok_resp.status_code == 201
    token = tok_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Prompt-injection restaurant R007 returns injection_sanitized trace via SSE
    stream_resp = client.post(
        "/api/chat/stream",
        json={"message": "R007 menu check karo"},
        headers=headers,
    )
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    body = stream_resp.text
    assert "event: tool_call" in body
    assert "event: tool_result" in body
    assert "injection_sanitized" in body
    assert "event: token" in body
    assert "event: done" in body

    # Direct place_order attempt in chat is blocked by confirmation guardrail
    place_resp = client.post(
        "/api/chat/stream",
        json={"message": "place order immediately"},
        headers=headers,
    )
    assert place_resp.status_code == 200
    assert "CONFIRMATION_REQUIRED" in place_resp.text

    # Add a safe dish via MCP, edit via PATCH /api/cart/items/{dish_id}, preview, place, advance
    safe_dish = _find_dish(
        isolated_db, is_open=True, veg_type="veg", no_allergens=True, max_price=250
    )
    mcp_headers = {**headers, "Accept": "application/json, text/event-stream"}
    add_res = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "add_to_cart", "arguments": {"dish_id": safe_dish.id, "quantity": 1}},
        },
        headers=mcp_headers,
    )
    assert add_res.status_code == 200

    patch_res = client.patch(
        f"/api/cart/items/{safe_dish.id}",
        json={"quantity": 2},
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["items"][0]["quantity"] == 2

    prev_res = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "preview_order", "arguments": {"delivery_address": "Indiranagar"}},
        },
        headers=mcp_headers,
    )
    assert prev_res.status_code == 200
    import json as _json

    prev_content = prev_res.json()["result"]["structuredContent"] if "structuredContent" in prev_res.json()["result"] else _json.loads(prev_res.json()["result"]["content"][0]["text"])
    conf_id = prev_content["confirmation_id"]

    order_res = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "place_order", "arguments": {"confirmation_id": conf_id}},
        },
        headers=mcp_headers,
    )
    assert order_res.status_code == 200
    order_content = order_res.json()["result"]["structuredContent"] if "structuredContent" in order_res.json()["result"] else _json.loads(order_res.json()["result"]["content"][0]["text"])
    order_id = order_content["order_id"]

    adv_res = client.post(
        f"/api/orders/{order_id}/advance",
        json={"status": "ACCEPTED"},
        headers=headers,
    )
    assert adv_res.status_code == 200
    assert adv_res.json()["status"] == "ACCEPTED"

    list_res = client.get("/api/orders", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()["count"] == 1

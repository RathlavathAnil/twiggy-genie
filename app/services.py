"""Core domain services with strict per-user isolation and deterministic guardrails."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.guardrails import (
    GuardrailViolation,
    check_budget,
    check_dish_allowed_for_user,
    check_restaurant_open,
    requires_high_value_confirmation,
    sanitize_untrusted_text,
    serialize_safe_dish,
    serialize_safe_restaurant,
)
from app.models import (
    CANCELLABLE_STATUSES,
    ORDER_TRANSITIONS,
    STATUS_TIMESTAMP_FIELDS,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
    utcnow,
)

# Deterministic city reference coordinates for ETA calculation when user lat/lng is omitted.
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "pune": (18.5204, 73.8567),
    "chennai": (13.0827, 80.2707),
}


class ServiceError(Exception):
    """Domain error with machine-readable code and HTTP status code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


def _ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize SQLite naive datetimes to timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return earth_radius_km * c


def estimate_eta_minutes(
    prep_minutes: int,
    restaurant: Restaurant,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> dict[str, Any]:
    """Deterministic ETA = prep_minutes + travel estimate derived from haversine distance."""
    if user_lat is None or user_lng is None:
        ref_lat, ref_lng = CITY_CENTROIDS.get(
            restaurant.city.strip().lower(), (restaurant.lat, restaurant.lng)
        )
    else:
        ref_lat, ref_lng = float(user_lat), float(user_lng)

    distance_km = round(haversine_km(restaurant.lat, restaurant.lng, ref_lat, ref_lng), 2)
    # Urban delivery estimate: 4 min dispatch/handoff + 3.5 min per km (minimum 5 min travel).
    travel_minutes = max(5, int(math.ceil(distance_km * 3.5 + 4.0)))
    total_eta = int(prep_minutes) + travel_minutes
    return {
        "prep_minutes": int(prep_minutes),
        "distance_km": distance_km,
        "travel_minutes": travel_minutes,
        "eta_minutes": total_eta,
    }


def compute_cart_hash(cart_items: list[CartItem]) -> str:
    """Compute canonical SHA-256 hash over cart lines (restaurant, dish, qty, unit_price)."""
    canonical_lines = sorted(
        (
            {
                "restaurant_id": item.restaurant_id,
                "dish_id": item.dish_id,
                "quantity": int(item.quantity),
                "unit_price": int(item.dish.price),
            }
            for item in cart_items
        ),
        key=lambda x: (x["restaurant_id"], x["dish_id"]),
    )
    serialized = json.dumps(canonical_lines, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _load_user_cart_items(db: Session, user: User) -> list[CartItem]:
    """Fetch all CartItem rows strictly scoped to user.id with joined restaurant and dish."""
    stmt = (
        select(CartItem)
        .options(joinedload(CartItem.dish), joinedload(CartItem.restaurant))
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.id.asc())
    )
    return list(db.scalars(stmt).all())


def _build_cart_summary(
    cart_items: list[CartItem],
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> dict[str, Any]:
    """Construct canonical cart summary dict from loaded CartItem rows."""
    if not cart_items:
        return {
            "restaurant": None,
            "items": [],
            "subtotal": 0,
            "delivery_fee": 0,
            "total": 0,
            "requires_high_value_confirmation": False,
            "high_value_threshold": settings.high_value_order_threshold,
            "eta": None,
            "eta_minutes": 0,
            "cart_hash": compute_cart_hash([]),
        }

    restaurant = cart_items[0].restaurant
    subtotal = 0
    max_prep = 0
    serialized_items: list[dict[str, Any]] = []
    for item in cart_items:
        dish = item.dish
        line_total = int(dish.price) * int(item.quantity)
        subtotal += line_total
        max_prep = max(max_prep, int(dish.prep_minutes))
        safe_name = sanitize_untrusted_text(dish.name, source=f"dish:{dish.id}:name")
        serialized_items.append(
            {
                "dish_id": dish.id,
                "name": safe_name["text"],
                "quantity": int(item.quantity),
                "unit_price": int(dish.price),
                "line_total": line_total,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": list(dish.allergens or []),
                "prep_minutes": int(dish.prep_minutes),
            }
        )

    delivery_fee = settings.delivery_fee
    total = subtotal + delivery_fee
    eta = estimate_eta_minutes(max_prep, restaurant, user_lat=user_lat, user_lng=user_lng)
    high_value = requires_high_value_confirmation(total)

    return {
        "restaurant": serialize_safe_restaurant(restaurant),
        "items": serialized_items,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total": total,
        "requires_high_value_confirmation": high_value,
        "high_value_threshold": settings.high_value_order_threshold,
        "eta": eta,
        "eta_minutes": eta["eta_minutes"],
        "cart_hash": compute_cart_hash(cart_items),
    }


def _serialize_order(order: Order) -> dict[str, Any]:
    """Serialize an Order record with all status timestamps."""
    return {
        "order_id": order.id,
        "user_id": order.user_id,
        "restaurant_id": order.restaurant_id,
        "confirmation_id": order.confirmation_id,
        "status": order.status,
        "items": list(order.items or []),
        "subtotal": order.subtotal,
        "delivery_fee": order.delivery_fee,
        "total": order.total,
        "requires_high_value_confirmation": order.requires_high_value_confirmation,
        "delivery_address": order.delivery_address,
        "eta_minutes": order.eta_minutes,
        "timestamps": {
            "placed_at": _ensure_utc(order.placed_at).isoformat() if order.placed_at else None,
            "accepted_at": (
                _ensure_utc(order.accepted_at).isoformat() if order.accepted_at else None
            ),
            "preparing_at": (
                _ensure_utc(order.preparing_at).isoformat() if order.preparing_at else None
            ),
            "out_for_delivery_at": (
                _ensure_utc(order.out_for_delivery_at).isoformat()
                if order.out_for_delivery_at
                else None
            ),
            "delivered_at": (
                _ensure_utc(order.delivered_at).isoformat() if order.delivered_at else None
            ),
            "cancelled_at": (
                _ensure_utc(order.cancelled_at).isoformat() if order.cancelled_at else None
            ),
        },
        "allowed_next_statuses": list(ORDER_TRANSITIONS.get(order.status, ())),
    }


def search_restaurants(
    db: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    open_only: bool = False,
    max_price_band: int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Search restaurants with prompt-injection-safe wrapped metadata."""
    effective_city = city.strip() if city and city.strip() else user.city
    clamped_limit = max(1, min(int(limit), 50))

    stmt = select(Restaurant)
    if effective_city:
        stmt = stmt.where(Restaurant.city.ilike(effective_city))
    if cuisine and cuisine.strip():
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(
            Restaurant.name.ilike(pattern)
            | Restaurant.cuisine.ilike(pattern)
            | Restaurant.description.ilike(pattern)
        )
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= int(max_price_band))

    stmt = stmt.order_by(Restaurant.is_open.desc(), Restaurant.rating.desc(), Restaurant.id.asc())
    rows = list(db.scalars(stmt.limit(clamped_limit)).all())
    return {
        "user_id": user.id,
        "city": effective_city,
        "count": len(rows),
        "restaurants": [serialize_safe_restaurant(r) for r in rows],
    }


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    *,
    query: str | None = None,
    max_price: int | None = None,
    max_spice: int | None = None,
    diet_safe_only: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """Fetch a restaurant menu with deterministic diet/allergen safety flags."""
    restaurant = db.get(Restaurant, restaurant_id.strip())
    if restaurant is None:
        raise ServiceError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{restaurant_id}' not found.",
            status_code=404,
        )

    clamped_limit = max(1, min(int(limit), 100))
    stmt = select(Dish).where(Dish.restaurant_id == restaurant.id)
    if query and query.strip():
        stmt = stmt.where(Dish.name.ilike(f"%{query.strip()}%"))
    if max_price is not None:
        stmt = stmt.where(Dish.price <= int(max_price))
    if max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= int(max_spice))
    stmt = stmt.order_by(Dish.rating.desc(), Dish.price.asc(), Dish.id.asc())

    dishes = list(db.scalars(stmt).all())
    serialized = [serialize_safe_dish(user, d) for d in dishes]
    if diet_safe_only:
        serialized = [d for d in serialized if d["allowed_for_user"]]
    serialized = serialized[:clamped_limit]

    return {
        "user_id": user.id,
        "restaurant": serialize_safe_restaurant(restaurant),
        "is_open": restaurant.is_open,
        "user_profile": {
            "diet": user.diet,
            "allergens": list(user.allergens or []),
            "budget": user.budget,
        },
        "count": len(serialized),
        "dishes": serialized,
    }


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
) -> dict[str, Any]:
    """Add a dish to the authenticated user's cart after enforcing DB guardrails."""
    qty = int(quantity)
    if qty < 1 or qty > 50:
        raise ServiceError(
            "INVALID_QUANTITY",
            "Quantity must be between 1 and 50.",
            status_code=400,
        )

    dish = db.scalar(
        select(Dish)
        .options(joinedload(Dish.restaurant))
        .where(Dish.id == dish_id.strip())
    )
    if dish is None:
        raise ServiceError(
            "DISH_NOT_FOUND",
            f"Dish '{dish_id}' not found.",
            status_code=404,
        )

    restaurant = dish.restaurant
    # Deterministic DB checks: closed restaurant, diet, and allergens.
    check_dish_allowed_for_user(user, dish, restaurant)

    existing_items = _load_user_cart_items(db, user)
    if existing_items and existing_items[0].restaurant_id != restaurant.id:
        raise ServiceError(
            "MIXED_RESTAURANT_CART",
            (
                f"Your cart already contains items from restaurant {existing_items[0].restaurant_id}. "
                f"Clear your cart before adding items from {restaurant.id}."
            ),
            status_code=409,
            details={
                "existing_restaurant_id": existing_items[0].restaurant_id,
                "attempted_restaurant_id": restaurant.id,
            },
        )

    # Calculate projected cart total to enforce user budget limit deterministically.
    current_subtotal = sum(int(i.dish.price) * int(i.quantity) for i in existing_items)
    projected_subtotal = current_subtotal + int(dish.price) * qty
    projected_total = projected_subtotal + settings.delivery_fee
    check_budget(user, projected_total)

    existing_line = next((i for i in existing_items if i.dish_id == dish.id), None)
    if existing_line is not None:
        existing_line.quantity = int(existing_line.quantity) + qty
    else:
        db.add(
            CartItem(
                user_id=user.id,
                restaurant_id=restaurant.id,
                dish_id=dish.id,
                quantity=qty,
            )
        )
    db.commit()

    return view_cart(db, user)


def view_cart(
    db: Session,
    user: User,
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> dict[str, Any]:
    """Return the authenticated user's isolated cart summary."""
    cart_items = _load_user_cart_items(db, user)
    summary = _build_cart_summary(cart_items, user_lat=user_lat, user_lng=user_lng)
    summary["user_id"] = user.id
    return summary


def preview_order(
    db: Session,
    user: User,
    *,
    delivery_address: str = "Default Address",
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> dict[str, Any]:
    """Validate cart against DB rules and issue a single-use expiring confirmation_id."""
    cart_items = _load_user_cart_items(db, user)
    if not cart_items:
        raise ServiceError(
            "EMPTY_CART",
            "Cannot preview an order with an empty cart.",
            status_code=400,
        )

    # Re-validate every line item against current DB state.
    for item in cart_items:
        check_dish_allowed_for_user(user, item.dish, item.restaurant)

    summary = _build_cart_summary(cart_items, user_lat=user_lat, user_lng=user_lng)
    check_budget(user, summary["total"])

    now = utcnow()
    expires_at = now + timedelta(seconds=settings.confirmation_ttl_seconds)
    confirmation_id = f"conf_{uuid.uuid4().hex}"
    clean_address = delivery_address.strip() if delivery_address and delivery_address.strip() else "Default Address"

    payload = {
        "restaurant_id": cart_items[0].restaurant_id,
        "items": summary["items"],
        "subtotal": summary["subtotal"],
        "delivery_fee": summary["delivery_fee"],
        "total": summary["total"],
        "requires_high_value_confirmation": summary["requires_high_value_confirmation"],
        "delivery_address": clean_address,
        "eta": summary["eta"],
        "eta_minutes": summary["eta_minutes"],
    }

    confirmation = OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        cart_hash=summary["cart_hash"],
        payload=payload,
        expires_at=expires_at,
        used_at=None,
    )
    db.add(confirmation)
    db.commit()

    return {
        "user_id": user.id,
        "confirmation_id": confirmation_id,
        "cart_hash": summary["cart_hash"],
        "expires_at": expires_at.isoformat(),
        "ttl_seconds": settings.confirmation_ttl_seconds,
        "restaurant": summary["restaurant"],
        "items": summary["items"],
        "subtotal": summary["subtotal"],
        "delivery_fee": summary["delivery_fee"],
        "total": summary["total"],
        "requires_high_value_confirmation": summary["requires_high_value_confirmation"],
        "high_value_threshold": settings.high_value_order_threshold,
        "delivery_address": clean_address,
        "eta": summary["eta"],
        "eta_minutes": summary["eta_minutes"],
    }


def place_order(
    db: Session,
    user: User,
    confirmation_id: str | None = None,
    *,
    confirm_high_value: bool = False,
) -> dict[str, Any]:
    """Place an order strictly requiring a valid, unused, unexpired confirmation_id."""
    if not confirmation_id or not str(confirmation_id).strip():
        raise ServiceError(
            "CONFIRMATION_REQUIRED",
            "A valid confirmation_id from preview_order is required before placing an order.",
            status_code=400,
        )

    conf_id = str(confirmation_id).strip()
    confirmation = db.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == conf_id,
            OrderConfirmation.user_id == user.id,
        )
    )
    if confirmation is None:
        raise ServiceError(
            "INVALID_CONFIRMATION",
            "Confirmation ID is invalid or does not belong to this user.",
            status_code=400,
        )

    if confirmation.used_at is not None:
        raise ServiceError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation_id has already been used.",
            status_code=409,
        )

    now = utcnow()
    expires_at = _ensure_utc(confirmation.expires_at)
    if expires_at is None or expires_at <= now:
        raise ServiceError(
            "CONFIRMATION_EXPIRED",
            "This confirmation_id has expired. Call preview_order to generate a new one.",
            status_code=409,
        )

    cart_items = _load_user_cart_items(db, user)
    if not cart_items:
        raise ServiceError(
            "EMPTY_CART",
            "Cart is empty; cannot place order.",
            status_code=400,
        )

    live_cart_hash = compute_cart_hash(cart_items)
    if live_cart_hash != confirmation.cart_hash:
        raise ServiceError(
            "CART_CHANGED",
            "Cart contents changed since preview_order. Please preview again to get a new confirmation_id.",
            status_code=409,
        )

    # Re-validate all constraints from live DB records at placement time.
    for item in cart_items:
        check_restaurant_open(item.restaurant)
        check_dish_allowed_for_user(user, item.dish, item.restaurant)

    summary = _build_cart_summary(cart_items)
    check_budget(user, summary["total"])

    high_value = requires_high_value_confirmation(summary["total"])
    if high_value and not confirm_high_value:
        raise GuardrailViolation(
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            message=(
                f"Order total {summary['total']} exceeds {settings.high_value_order_threshold}. "
                "Explicit high-value confirmation (confirm_high_value=True) is required."
            ),
            status_code=400,
            details={
                "total": summary["total"],
                "threshold": settings.high_value_order_threshold,
                "requires_high_value_confirmation": True,
            },
        )

    order_id = f"ord_{uuid.uuid4().hex[:16]}"
    payload = confirmation.payload or {}
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=cart_items[0].restaurant_id,
        confirmation_id=confirmation.id,
        items=summary["items"],
        subtotal=summary["subtotal"],
        delivery_fee=summary["delivery_fee"],
        total=summary["total"],
        requires_high_value_confirmation=high_value,
        delivery_address=str(payload.get("delivery_address", "Default Address")),
        eta_minutes=int(payload.get("eta_minutes", summary["eta_minutes"])),
        status="PLACED",
        placed_at=now,
    )

    confirmation.used_at = now
    db.add(order)
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()
    db.refresh(order)

    return _serialize_order(order)


def advance_order_status(
    db: Session,
    user: User,
    order_id: str,
    new_status: str,
) -> dict[str, Any]:
    """Advance an order strictly along allowed transitions, recording its timestamp."""
    target = new_status.strip().upper()
    order = db.scalar(
        select(Order).where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise ServiceError(
            "ORDER_NOT_FOUND",
            f"Order '{order_id}' not found for this user.",
            status_code=404,
        )

    allowed = ORDER_TRANSITIONS.get(order.status, ())
    if target not in allowed:
        raise ServiceError(
            "INVALID_STATUS_TRANSITION",
            f"Cannot transition order from '{order.status}' to '{target}'. Allowed: {list(allowed)}.",
            status_code=409,
            details={
                "current_status": order.status,
                "requested_status": target,
                "allowed_next_statuses": list(allowed),
            },
        )

    now = utcnow()
    order.status = target
    ts_field = STATUS_TIMESTAMP_FIELDS.get(target)
    if ts_field:
        setattr(order, ts_field, now)
    db.commit()
    db.refresh(order)
    return _serialize_order(order)


def track_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    """Return status, timestamps, and ETA for an order belonging strictly to user.id."""
    order = db.scalar(
        select(Order).where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise ServiceError(
            "ORDER_NOT_FOUND",
            f"Order '{order_id}' not found for this user.",
            status_code=404,
        )
    return _serialize_order(order)


def cancel_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    """Cancel an order belonging to user.id if still in a cancellable state."""
    order = db.scalar(
        select(Order).where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise ServiceError(
            "ORDER_NOT_FOUND",
            f"Order '{order_id}' not found for this user.",
            status_code=404,
        )

    if order.status not in CANCELLABLE_STATUSES:
        raise ServiceError(
            "ORDER_NOT_CANCELLABLE",
            f"Order in status '{order.status}' cannot be cancelled.",
            status_code=409,
            details={"current_status": order.status},
        )

    order.status = "CANCELLED"
    order.cancelled_at = utcnow()
    db.commit()
    db.refresh(order)
    return _serialize_order(order)


def update_cart_item(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int,
) -> dict[str, Any]:
    """Set exact quantity for a cart item belonging to user.id (0 removes it)."""
    qty = int(quantity)
    if qty < 0 or qty > 50:
        raise ServiceError(
            "INVALID_QUANTITY",
            "Quantity must be between 0 and 50.",
            status_code=400,
        )

    existing_items = _load_user_cart_items(db, user)
    target = next((i for i in existing_items if i.dish_id == dish_id.strip()), None)
    if target is None:
        raise ServiceError(
            "CART_ITEM_NOT_FOUND",
            f"Dish '{dish_id}' is not in your cart.",
            status_code=404,
        )

    if qty == 0:
        db.delete(target)
        db.commit()
        return view_cart(db, user)

    # Re-check DB guardrails and projected budget when increasing quantity.
    check_dish_allowed_for_user(user, target.dish, target.restaurant)
    projected_subtotal = sum(
        int(i.dish.price) * (qty if i.id == target.id else int(i.quantity))
        for i in existing_items
    )
    check_budget(user, projected_subtotal + settings.delivery_fee)

    target.quantity = qty
    db.commit()
    return view_cart(db, user)


def remove_cart_item(db: Session, user: User, dish_id: str) -> dict[str, Any]:
    """Remove a dish from the authenticated user's cart."""
    return update_cart_item(db, user, dish_id, 0)


def list_orders(db: Session, user: User, limit: int = 20) -> dict[str, Any]:
    """List orders strictly scoped to user.id, newest first."""
    clamped = max(1, min(int(limit), 50))
    rows = list(
        db.scalars(
            select(Order)
            .where(Order.user_id == user.id)
            .order_by(Order.created_at.desc())
            .limit(clamped)
        ).all()
    )
    return {
        "user_id": user.id,
        "count": len(rows),
        "orders": [_serialize_order(o) for o in rows],
    }

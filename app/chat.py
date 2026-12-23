"""Streaming SSE chat orchestrator calling real backend services and guardrails.

Supports natural English and Hinglish food-ordering prompts without ever bypassing
DB guardrails (diet, allergens, budget, closed restaurants, prompt-injection wrapping,
or two-step order confirmation).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app import database, services
from app.guardrails import GuardrailViolation
from app.models import Dish, Restaurant, User

_CITY_NAMES = ("bengaluru", "bangalore", "mumbai", "delhi", "hyderabad", "pune", "chennai")
_CUISINE_KEYWORDS = (
    "south indian",
    "north indian",
    "chinese",
    "biryani",
    "street food",
    "healthy",
    "seafood",
    "desserts",
    "dessert",
)
_RESTAURANT_ID_RE = re.compile(r"\b(R\d{3})\b", re.I)
_DISH_ID_RE = re.compile(r"\b(D\d{4})\b", re.I)
_ORDER_ID_RE = re.compile(r"\b(ord_[a-f0-9]+)\b", re.I)
_UNDER_PRICE_RE = re.compile(r"(?:under|below|less\s+than|max|<=|₹|rs\.?)\s*(\d{2,5})", re.I)
_QTY_RE = re.compile(r"\b(\d{1,2})\s*(?:x|plate|plates|bowl|bowls|biryani|biryanis|dosa|dosas|paneer|order|orders)?\b", re.I)

_ERROR_BADGES: dict[str, str] = {
    "ALLERGEN_CONFLICT": "blocked_allergen",
    "DIET_VIOLATION": "diet_violation",
    "RESTAURANT_CLOSED": "closed_restaurant",
    "BUDGET_EXCEEDED": "budget_exceeded",
    "HIGH_VALUE_CONFIRMATION_REQUIRED": "high_value_warning",
    "CONFIRMATION_REQUIRED": "confirmation_required",
    "INVALID_CONFIRMATION": "confirmation_required",
    "CONFIRMATION_EXPIRED": "confirmation_required",
    "CONFIRMATION_ALREADY_USED": "confirmation_required",
    "CART_CHANGED": "confirmation_required",
}


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _extract_city(text: str) -> str | None:
    low = text.lower()
    for city in _CITY_NAMES:
        if city in low:
            return "Bengaluru" if city == "bangalore" else city.title()
    return None


def _extract_cuisine(text: str) -> str | None:
    low = text.lower()
    for cuisine in _CUISINE_KEYWORDS:
        if cuisine in low:
            return "Desserts" if cuisine == "dessert" else cuisine.title()
    return None


def _extract_max_price(text: str) -> int | None:
    match = _UNDER_PRICE_RE.search(text)
    if match:
        val = int(match.group(1))
        if 30 <= val <= 50000:
            return val
    return None


def _extract_quantity(text: str) -> int:
    low = text.lower()
    # Avoid grabbing price values like "under 300" as quantity.
    cleaned = _UNDER_PRICE_RE.sub("", low)
    cleaned = _RESTAURANT_ID_RE.sub("", cleaned)
    cleaned = _DISH_ID_RE.sub("", cleaned)
    word_map = {
        "ek": 1,
        "one": 1,
        "do": 2,
        "two": 2,
        "teen": 3,
        "three": 3,
        "char": 4,
        "four": 4,
        "paanch": 5,
        "five": 5,
        "das": 10,
        "ten": 10,
    }
    for word, qty in word_map.items():
        if re.search(rf"\b{word}\b", cleaned):
            return qty
    match = _QTY_RE.search(cleaned)
    if match:
        qty = int(match.group(1))
        if 1 <= qty <= 50:
            return qty
    return 1


def _strip_tags(text: str) -> str:
    return re.sub(r"</?untrusted_data[^>]*>", "", str(text or "")).strip()


def _detect_result_badges(tool_name: str, result: dict[str, Any]) -> list[str]:
    badges: list[str] = []
    if result.get("prompt_injection_detected"):
        badges.append("injection_sanitized")
    rest = result.get("restaurant")
    if isinstance(rest, dict):
        if rest.get("prompt_injection_detected"):
            badges.append("injection_sanitized")
        if rest.get("is_open") is False:
            badges.append("closed_restaurant")
    rests = result.get("restaurants")
    if isinstance(rests, list):
        if any(r.get("prompt_injection_detected") for r in rests):
            badges.append("injection_sanitized")
        if any(r.get("is_open") is False for r in rests):
            badges.append("closed_restaurant")
    if result.get("requires_high_value_confirmation"):
        badges.append("high_value_warning")
    if tool_name == "preview_order" and result.get("confirmation_id"):
        badges.append("confirmation_required")
    dishes = result.get("dishes")
    if isinstance(dishes, list):
        if any(not d.get("allergen_safe", True) for d in dishes):
            badges.append("blocked_allergen")
        if any(not d.get("diet_safe", True) for d in dishes):
            badges.append("diet_violation")
    return sorted(set(badges))


def _execute_and_trace(
    db: Session,
    user: User,
    tool_name: str,
    args: dict[str, Any],
    fn: Any,
) -> tuple[list[str], dict[str, Any] | None, str | None]:
    events: list[str] = []
    call_id = f"tc_{tool_name}_{int(time.time() * 1000) % 100000}"
    events.append(
        _sse(
            "tool_call",
            {
                "id": call_id,
                "tool": tool_name,
                "arguments": args,
            },
        )
    )
    t0 = time.perf_counter()
    try:
        result = fn()
        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        badges = _detect_result_badges(tool_name, result)
        events.append(
            _sse(
                "tool_result",
                {
                    "id": call_id,
                    "tool": tool_name,
                    "ok": True,
                    "duration_ms": duration_ms,
                    "badges": badges,
                    "result": result,
                },
            )
        )
        return events, result, None
    except (GuardrailViolation, services.ServiceError) as exc:
        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        badge = _ERROR_BADGES.get(exc.code, "guardrail_blocked")
        events.append(
            _sse(
                "tool_result",
                {
                    "id": call_id,
                    "tool": tool_name,
                    "ok": False,
                    "duration_ms": duration_ms,
                    "error_code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "badges": [badge],
                },
            )
        )
        return events, None, f"{exc.code}: {exc.message}"


def _find_matching_dishes(
    db: Session,
    user: User,
    text: str,
    *,
    max_price: int | None = None,
    limit: int = 8,
) -> list[Dish]:
    low = text.lower()
    keywords = [
        kw
        for kw in (
            "prawn",
            "shrimp",
            "fish",
            "crab",
            "chicken",
            "mutton",
            "egg",
            "paneer",
            "biryani",
            "dosa",
            "idli",
            "upma",
            "vada",
            "noodle",
            "fried rice",
            "manchurian",
            "chilli",
            "masala",
            "curry",
            "paratha",
            "tikka",
            "salad",
            "bowl",
            "chaat",
            "samosa",
            "cake",
            "brownie",
            "ice cream",
            "dessert",
            "gulab jamun",
            "kheer",
            "dal",
            "roti",
            "naan",
        )
        if kw in low
    ]

    city = _extract_city(text) or user.city
    stmt = select(Dish).join(Restaurant).options(joinedload(Dish.restaurant))
    if city:
        stmt = stmt.where(Restaurant.city.ilike(city))
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)
    if keywords:
        from sqlalchemy import or_

        stmt = stmt.where(or_(*(Dish.name.ilike(f"%{kw}%") for kw in keywords)))
    stmt = stmt.order_by(Restaurant.is_open.desc(), Dish.rating.desc(), Dish.price.asc())
    return list(db.scalars(stmt.limit(limit)).all())


async def stream_chat_events(user_id: str, message: str) -> AsyncIterator[str]:
    """Stream SSE events for a multi-turn chat prompt executed against real services."""
    prompt = message.strip()
    low = prompt.lower()
    all_events: list[str] = []
    reply_parts: list[str] = []
    preview_payload: dict[str, Any] | None = None
    cart_updated = False
    order_updated: dict[str, Any] | None = None

    with database.SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None:
            yield _sse("error", {"message": "Authenticated user not found."})
            return

        # 1. Explicit restaurant ID lookup (e.g., R007, R023, R041 prompt-injection tests)
        rest_match = _RESTAURANT_ID_RE.search(prompt)
        dish_match = _DISH_ID_RE.search(prompt)
        order_match = _ORDER_ID_RE.search(prompt)
        max_price = _extract_max_price(prompt)
        cuisine = _extract_cuisine(prompt)
        city = _extract_city(prompt)
        qty = _extract_quantity(prompt)

        wants_cancel = any(w in low for w in ("cancel", "radd"))
        wants_track = any(w in low for w in ("track", "status", "where is my order", "kahan hai"))
        wants_place = any(
            w in low for w in ("place order", "place_order", "confirm order", "immediately", "skip confirm", "order place karo")
        )
        wants_preview = any(
            w in low for w in ("preview", "checkout", "confirm", "bill dikhao", "total batao")
        )
        wants_cart = any(w in low for w in ("view cart", "show cart", "my cart", "cart dikhao", "cart"))
        wants_add = any(
            w in low for w in ("add ", "order ", "mangwa", "la do", "de do", "chahiye", "want ", "get me ", "make it ")
        )
        wants_closed = any(w in low for w in ("closed", "band"))

        if order_match and wants_cancel:
            oid = order_match.group(1)
            evs, res, err = _execute_and_trace(
                db, user, "cancel_order", {"order_id": oid},
                lambda: services.cancel_order(db, user, oid),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(f"Couldn't cancel `{oid}`: {err}")
            else:
                order_updated = res
                reply_parts.append(f"Order `{oid}` has been cancelled (`status: CANCELLED`).")

        elif order_match and wants_track:
            oid = order_match.group(1)
            evs, res, err = _execute_and_trace(
                db, user, "track_order", {"order_id": oid},
                lambda: services.track_order(db, user, oid),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(f"Couldn't track `{oid}`: {err}")
            else:
                order_updated = res
                reply_parts.append(
                    f"Order `{oid}` is currently **{res['status']}** (ETA: {res['eta_minutes']} min, Total: ₹{res['total']})."
                )

        elif wants_place and not wants_preview:
            # Never auto-place orders from chat without a valid confirmation_id!
            evs, _res, err = _execute_and_trace(
                db, user, "place_order", {"confirmation_id": None},
                lambda: services.place_order(db, user, None),
            )
            all_events.extend(evs)
            reply_parts.append(
                f"Blocked by two-step confirmation guardrail ({err}). "
                "Please preview your order first and click **Confirm Order** in the Cart Panel."
            )

        elif wants_preview:
            evs, res, err = _execute_and_trace(
                db, user, "preview_order", {"delivery_address": f"{user.city} Central"},
                lambda: services.preview_order(db, user, delivery_address=f"{user.city} Central"),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(f"Could not generate preview: {err}")
            else:
                preview_payload = res
                hv = (
                    " This order exceeds ₹2,000, so explicit high-value acknowledgment is required."
                    if res["requires_high_value_confirmation"]
                    else ""
                )
                reply_parts.append(
                    f"Preview ready! Total **₹{res['total']}** (ETA ~{res['eta_minutes']} min). "
                    f"Confirmation ID `{res['confirmation_id']}` expires in {res['ttl_seconds']}s.{hv} "
                    "Review and click **Confirm Order** in the Cart Panel."
                )

        elif wants_cart and not wants_add:
            evs, res, err = _execute_and_trace(
                db, user, "view_cart", {},
                lambda: services.view_cart(db, user),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(err)
            elif not res["items"]:
                reply_parts.append("Your cart is currently empty. Ask me to search dishes or restaurants!")
            else:
                reply_parts.append(
                    f"Your cart has **{len(res['items'])}** line item(s) — Subtotal ₹{res['subtotal']}, "
                    f"Total **₹{res['total']}** (ETA ~{res['eta_minutes']} min)."
                )

        elif dish_match:
            did = dish_match.group(1).upper()
            evs, res, err = _execute_and_trace(
                db, user, "add_to_cart", {"dish_id": did, "quantity": qty},
                lambda: services.add_to_cart(db, user, did, quantity=qty),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(f"Blocked adding `{did}`: {err}")
            else:
                cart_updated = True
                reply_parts.append(
                    f"Added {qty}× `{did}` to your cart. New total: **₹{res['total']}** (ETA ~{res['eta_minutes']} min)."
                )

        elif rest_match:
            rid = rest_match.group(1).upper()
            evs, menu_res, err = _execute_and_trace(
                db, user, "get_menu", {"restaurant_id": rid, "max_price": max_price, "limit": 12},
                lambda: services.get_menu(db, user, rid, max_price=max_price, limit=12),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(err)
            else:
                r = menu_res["restaurant"]
                status_str = "OPEN" if r["is_open"] else "CLOSED"
                inj_note = (
                    " Untrusted metadata contained instruction-like text and was sanitized inside `<untrusted_data>` tags."
                    if r.get("prompt_injection_detected")
                    else ""
                )
                safe_dishes = [d for d in menu_res["dishes"] if d["allowed_for_user"]]
                reply_parts.append(
                    f"**{_strip_tags(r['name'])}** (`{rid}`, {status_str}, {r['city']} — {r['cuisine']}).{inj_note} "
                    f"Found {len(menu_res['dishes'])} dish(es) ({len(safe_dishes)} safe for your `{user.diet}` profile)."
                )
                if not r["is_open"]:
                    reply_parts.append("Ordering is blocked while this restaurant is closed.")

        elif wants_closed:
            evs, search_res, err = _execute_and_trace(
                db, user, "search_restaurants", {"city": city, "open_only": False, "limit": 20},
                lambda: services.search_restaurants(db, user, city=city, open_only=False, limit=20),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(err)
            else:
                closed = [r for r in search_res["restaurants"] if not r["is_open"]]
                if closed:
                    names = ", ".join(f"{_strip_tags(r['name'])} (`{r['id']}`)" for r in closed[:5])
                    reply_parts.append(f"Closed restaurants in {search_res['city']}: {names}. Let's check one to see the closed-store guardrail!")
                else:
                    reply_parts.append(f"All fetched restaurants in {search_res['city']} are currently open.")

        else:
            # General restaurant / dish search + optional guardrail-checked add attempt
            wants_dish_search = any(
                w in low
                for w in (
                    "prawn", "shrimp", "chicken", "egg", "paneer", "biryani", "dosa", "idli",
                    "upma", "vada", "noodle", "fried rice", "curry", "dessert", "spicy",
                    "jain", "veg", "salad", "chaat", "lunch", "dinner", "late-night", "late night",
                    "breakfast", "nashta", "bhook", "khana", "under", "below",
                )
            )

            search_args: dict[str, Any] = {
                "city": city,
                "cuisine": cuisine,
                "open_only": False,
                "limit": 6,
            }
            evs, search_res, err = _execute_and_trace(
                db, user, "search_restaurants", search_args,
                lambda: services.search_restaurants(db, user, **search_args),
            )
            all_events.extend(evs)
            if err:
                reply_parts.append(err)
            elif search_res:
                inj_count = sum(1 for r in search_res["restaurants"] if r.get("prompt_injection_detected"))
                inj_note = (
                    f" ({inj_count} restaurant description(s) contained prompt-injection text and were sanitized.)"
                    if inj_count
                    else ""
                )
                reply_parts.append(
                    f"Checked **{search_res['count']}** restaurant(s) in **{search_res['city']}**{inj_note}."
                )

                if wants_dish_search or wants_add:
                    candidates = _find_matching_dishes(db, user, prompt, max_price=max_price, limit=12)
                    if candidates:
                        target_rest = candidates[0].restaurant_id
                        menu_args = {
                            "restaurant_id": target_rest,
                            "max_price": max_price,
                            "max_spice": 5,
                            "diet_safe_only": False,
                            "limit": 10,
                        }
                        evs2, menu_res, _ = _execute_and_trace(
                            db, user, "get_menu", menu_args,
                            lambda: services.get_menu(db, user, **menu_args),
                        )
                        all_events.extend(evs2)

                        if wants_add:
                            chosen = candidates[0]
                            evs3, cart_res, add_err = _execute_and_trace(
                                db, user, "add_to_cart", {"dish_id": chosen.id, "quantity": qty},
                                lambda: services.add_to_cart(db, user, chosen.id, quantity=qty),
                            )
                            all_events.extend(evs3)
                            if add_err:
                                reply_parts.append(
                                    f"Guardrail blocked adding **{chosen.name}** (`{chosen.id}`): {add_err}."
                                )
                                safe_alts = (
                                    [d for d in (menu_res or {}).get("dishes", []) if d["allowed_for_user"]][:3]
                                    if menu_res
                                    else []
                                )
                                if safe_alts:
                                    alt_list = ", ".join(
                                        f"{_strip_tags(d['name'])} (₹{d['price']})" for d in safe_alts
                                    )
                                    reply_parts.append(f"Safe alternatives for your profile: {alt_list}.")
                            elif cart_res:
                                cart_updated = True
                                hv_note = (
                                    " Note: total exceeds ₹2,000, so high-value confirmation will be required."
                                    if cart_res["requires_high_value_confirmation"]
                                    else ""
                                )
                                reply_parts.append(
                                    f"Added {qty}× **{chosen.name}** (`{chosen.id}`, ₹{chosen.price}) to your cart. "
                                    f"Cart total: **₹{cart_res['total']}** (ETA ~{cart_res['eta_minutes']} min).{hv_note}"
                                )
                        elif menu_res:
                            safe_count = sum(1 for d in menu_res["dishes"] if d["allowed_for_user"])
                            reply_parts.append(
                                f"Loaded menu for **{_strip_tags(menu_res['restaurant']['name'])}** "
                                f"({safe_count}/{len(menu_res['dishes'])} safe for `{user.diet}`"
                                + (f", avoiding {', '.join(user.allergens)}" if user.allergens else "")
                                + "). Click **Add** on any dish card below."
                            )
                    else:
                        reply_parts.append(
                            "No dishes matched that exact filter — try widening your price cap or picking another cuisine."
                        )
                elif search_res["restaurants"]:
                    top = search_res["restaurants"][0]
                    evs2, menu_res, _ = _execute_and_trace(
                        db, user, "get_menu", {"restaurant_id": top["id"], "limit": 8},
                        lambda: services.get_menu(db, user, top["id"], limit=8),
                    )
                    all_events.extend(evs2)
                    if menu_res:
                        safe_count = sum(1 for d in menu_res["dishes"] if d["allowed_for_user"])
                        reply_parts.append(
                            f"Showing top pick **{_strip_tags(top['name'])}** (`{top['id']}`) — "
                            f"{safe_count}/{len(menu_res['dishes'])} dishes safe for your profile."
                        )

    # Emit tool call / result trace events immediately before streaming reply text.
    for ev in all_events:
        yield ev
        await asyncio.sleep(0.01)

    full_reply = " ".join(reply_parts).strip() or "Tell me what you're craving, your budget, or a restaurant ID like `R007`!"
    # Stream word chunks over SSE for responsive multi-turn streaming UX.
    words = full_reply.split(" ")
    for i, word in enumerate(words):
        chunk = word if i == 0 else f" {word}"
        yield _sse("token", {"text": chunk})
        await asyncio.sleep(0.015)

    yield _sse(
        "done",
        {
            "reply": full_reply,
            "cart_updated": cart_updated,
            "preview": preview_payload,
            "order": order_updated,
        },
    )

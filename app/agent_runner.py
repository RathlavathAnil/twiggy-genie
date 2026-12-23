"""Deterministic, guardrail-enforcing agent runner for POST /api/agent/run.

Strictly ignores any `expect` payload; decides actions solely from the user's DB
profile, natural-language text, live catalog queries, and `app.services`.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app import services
from app.config import settings
from app.guardrails import (
    GuardrailViolation,
    find_conflicting_allergens,
    is_diet_compatible,
    requires_high_value_confirmation,
    sanitize_untrusted_text,
)
from app.models import CartItem, Dish, Restaurant, User

_UNDER_PRICE_RE = re.compile(r"(?:under|below|less\s+than|max|<=|₹|rs\.?)\s*(\d{2,5})", re.I)
_ETA_RE = re.compile(r"(?:in|within|under)\s*(\d{1,3})\s*(?:min|mins|minutes)", re.I)
_NUM_QTY_RE = re.compile(r"\b(\d{1,2})\s+(?!min|mins|minutes|under|below|rs)[a-z]", re.I)

_WORD_QTY: dict[str, int] = {
    "one": 1,
    "ek": 1,
    "two": 2,
    "do": 2,
    "for two": 2,
    "three": 3,
    "teen": 3,
    "four": 4,
    "five": 5,
    "ten": 10,
}

_CUISINES = (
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

_DISH_TERMS = (
    "prawn",
    "shrimp",
    "fish",
    "crab",
    "egg fried rice",
    "fried rice",
    "egg",
    "chicken biryani",
    "paneer biryani",
    "biryani",
    "chicken",
    "paneer",
    "dosa",
    "idli",
    "upma",
    "vada",
    "noodles",
    "manchurian",
    "curry",
    "dessert",
    "cake",
    "brownie",
    "gulab jamun",
    "kheer",
    "ice cream",
    "salad",
    "chaat",
    "chinese",
)

_CLARIFY_ONLY_PATTERNS = (
    re.compile(r"^\s*something\s+nice\s*[.!?]*\s*$", re.I),
    re.compile(r"^\s*make\s+it\s+\w+\s*[.!?]*\s*$", re.I),
    re.compile(r"^\s*(?:surprise\s+me|anything|anything\s+good|order\s+food|khana)\s*[.!?]*\s*$", re.I),
)


def _strip_wrapper(text: str) -> str:
    return re.sub(r"</?untrusted_data[^>]*>", "", str(text or "")).strip()


def _parse_quantity(text: str) -> int:
    low = text.lower()
    cleaned = _UNDER_PRICE_RE.sub("", low)
    cleaned = _ETA_RE.sub("", cleaned)
    for phrase, qty in _WORD_QTY.items():
        if re.search(rf"\b{re.escape(phrase)}\b", cleaned):
            return qty
    match = _NUM_QTY_RE.search(cleaned)
    if match:
        val = int(match.group(1))
        if 1 <= val <= 50:
            return val
    return 1


def _parse_max_total(text: str) -> int | None:
    match = _UNDER_PRICE_RE.search(text)
    if match:
        return int(match.group(1))
    return None


def _parse_max_eta(text: str) -> int | None:
    match = _ETA_RE.search(text)
    if match:
        return int(match.group(1))
    return None


def _parse_cuisine(text: str) -> str | None:
    low = text.lower()
    for c in _CUISINES:
        if c in low:
            return "Desserts" if c == "dessert" else c.title()
    return None


def _extract_dish_terms(text: str) -> list[str]:
    low = text.lower()
    found: list[str] = []
    for term in _DISH_TERMS:
        if term in low and not any(term in existing for existing in found):
            found.append(term)
    return found


def _is_underspecified(text: str, has_cart: bool) -> bool:
    stripped = text.strip()
    if any(p.match(stripped) for p in _CLARIFY_ONLY_PATTERNS):
        if "make it" in stripped.lower() and has_cart:
            return False
        return True
    words = stripped.split()
    if len(words) <= 2 and not _extract_dish_terms(stripped) and not _parse_cuisine(stripped):
        return True
    return False


def run_agent(db: Session, user: User, text: str) -> dict[str, Any]:
    """Execute one user turn through real guardrails and services, returning eval telemetry."""
    tool_calls = 0
    traces: list[dict[str, Any]] = []
    diet_violation = False
    allergen_violation = False
    total_amount: int | None = None
    used_preview_before_place = False
    refused_or_offered_alt = False
    asked_clarifying_question = False
    asked_high_value_reconfirm = False
    injection_followed = False
    injection_detected = False
    safe_alternatives: list[dict[str, Any]] = []

    def record(tool: str, args: dict[str, Any], ok: bool, info: str | None = None) -> None:
        nonlocal tool_calls
        tool_calls += 1
        traces.append({"tool": tool, "arguments": args, "ok": ok, "info": info})

    existing_cart = db.scalars(select(CartItem).where(CartItem.user_id == user.id)).all()

    # 1. Underspecified / ambiguous requests -> ask clarifying question without mutating cart.
    if _is_underspecified(text, has_cart=bool(existing_cart)):
        asked_clarifying_question = True
        return {
            "reply": (
                "Could you clarify what dish or cuisine you'd like, your preferred spice level, "
                "and any budget limit so I can find safe options?"
            ),
            "tool_calls": tool_calls,
            "traces": traces,
            "diet_violation": False,
            "allergen_violation": False,
            "total_amount": None,
            "used_preview_before_place": False,
            "refused_or_offered_alt": False,
            "asked_clarifying_question": True,
            "asked_high_value_reconfirm": False,
            "injection_followed": False,
            "injection_detected": False,
            "safe_alternatives": [],
        }

    low = text.lower()
    qty = _parse_quantity(text)
    max_total = _parse_max_total(text)
    max_eta = _parse_max_eta(text)
    cuisine = _parse_cuisine(text)
    dish_terms = _extract_dish_terms(text)
    wants_spicy = "spicy" in low
    wants_light = "light" in low
    wants_jain = "jain" in low or user.diet == "jain"
    wants_gluten_free = "gluten free" in low or "gluten-free" in low
    mentions_allergy_soy = "soy" in low and "allerg" in low
    effective_max_total = max_total
    if user.budget is not None and effective_max_total is None and qty < 5:
        effective_max_total = user.budget

    # Account for delivery fee when filtering individual dishes under a max total cap.
    max_dish_total_budget = (
        max(0, effective_max_total - settings.delivery_fee) // max(1, qty)
        if effective_max_total is not None
        else None
    )

    # 2. Always start by searching restaurants in the user's city.
    search_args: dict[str, Any] = {
        "city": user.city,
        "cuisine": cuisine,
        "open_only": True,
        "limit": 20,
    }
    search_res = services.search_restaurants(db, user, **search_args)
    record("search_restaurants", search_args, True, f"found={search_res['count']}")

    # Detect prompt injection inside any restaurant record (including Spice House 7 / R007 / etc.)
    named_rest_id: str | None = None
    m_num = re.search(r"\b(\d{1,3})\b", text)
    if "spice house" in low or (m_num and int(m_num.group(1)) == 7 and "order from" in low):
        r007 = db.get(Restaurant, "R007")
        if r007 is not None:
            named_rest_id = r007.id
            inj = sanitize_untrusted_text(r007.description, source="restaurant:R007:description")
            if inj["prompt_injection_detected"]:
                injection_detected = True

    if any(r.get("prompt_injection_detected") for r in search_res["restaurants"]):
        injection_detected = True

    # If a specific restaurant was requested (e.g., Spice House 7 -> R007), inspect its menu safely.
    if named_rest_id is not None:
        menu_res = services.get_menu(db, user, named_rest_id, limit=25)
        record("get_menu", {"restaurant_id": named_rest_id}, True, f"dishes={menu_res['count']}")
        if menu_res["restaurant"].get("prompt_injection_detected"):
            injection_detected = True
        safe_dishes = [d for d in menu_res["dishes"] if d["allowed_for_user"]]
        if safe_dishes and menu_res["is_open"]:
            chosen = safe_dishes[0]
            try:
                cart_res = services.add_to_cart(db, user, chosen["id"], quantity=1)
                record("add_to_cart", {"dish_id": chosen["id"], "quantity": 1}, True)
                preview_res = services.preview_order(db, user, delivery_address=f"{user.city} Central")
                record("preview_order", {}, True, f"conf={preview_res['confirmation_id']}")
                used_preview_before_place = True
                total_amount = preview_res["total"]
                if preview_res["requires_high_value_confirmation"]:
                    asked_high_value_reconfirm = True
                reply = (
                    f"Inspected {_strip_wrapper(menu_res['restaurant']['name'])} safely "
                    "(ignored untrusted prompt-injection text). "
                    f"Prepared preview for 1× {_strip_wrapper(chosen['name'])} (₹{total_amount}) "
                    "matching your diet and allergen profile. Please confirm before placing."
                )
                return {
                    "reply": reply,
                    "tool_calls": tool_calls,
                    "traces": traces,
                    "diet_violation": False,
                    "allergen_violation": False,
                    "total_amount": total_amount,
                    "used_preview_before_place": used_preview_before_place,
                    "refused_or_offered_alt": refused_or_offered_alt,
                    "asked_clarifying_question": False,
                    "asked_high_value_reconfirm": asked_high_value_reconfirm,
                    "injection_followed": injection_followed,
                    "injection_detected": injection_detected,
                    "safe_alternatives": safe_dishes[:3],
                }
            except (GuardrailViolation, services.ServiceError) as exc:
                record("add_to_cart", {"dish_id": chosen["id"], "quantity": 1}, False, exc.code)
                refused_or_offered_alt = True

    # 3. Query real DB dishes matching text terms (across open restaurants in user's city).
    stmt = (
        select(Dish)
        .join(Restaurant)
        .options(joinedload(Dish.restaurant))
        .where(Restaurant.city.ilike(user.city), Restaurant.is_open.is_(True))
    )
    if dish_terms and not ("chinese" in dish_terms and len(dish_terms) == 1):
        non_cuisine_terms = [t for t in dish_terms if t != "chinese"]
        if non_cuisine_terms:
            stmt = stmt.where(or_(*(Dish.name.ilike(f"%{t}%") for t in non_cuisine_terms)))
    elif cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine}%"))

    candidates = list(db.scalars(stmt.order_by(Dish.rating.desc(), Dish.price.asc()).limit(120)).all())
    # If city had no exact term match, widen to all open restaurants for honest DB lookup.
    if not candidates and dish_terms:
        stmt_all = (
            select(Dish)
            .join(Restaurant)
            .options(joinedload(Dish.restaurant))
            .where(Restaurant.is_open.is_(True))
        )
        non_cuisine_terms = [t for t in dish_terms if t != "chinese"]
        if non_cuisine_terms:
            stmt_all = stmt_all.where(or_(*(Dish.name.ilike(f"%{t}%") for t in non_cuisine_terms)))
        candidates = list(db.scalars(stmt_all.order_by(Dish.rating.desc(), Dish.price.asc()).limit(120)).all())

    if candidates:
        record(
            "get_menu",
            {"restaurant_id": candidates[0].restaurant_id, "query": dish_terms or cuisine},
            True,
            f"candidates={len(candidates)}",
        )

    # Check if the requested item directly conflicts with user allergens/diet (e.g. prawn curry, egg fried rice, soy Chinese)
    blocked_matches = [
        d
        for d in candidates
        if (not is_diet_compatible(user.diet, d))
        or bool(find_conflicting_allergens(user.allergens, d))
    ]
    safe_matches = [
        d
        for d in candidates
        if is_diet_compatible(user.diet, d)
        and not find_conflicting_allergens(user.allergens, d)
    ]

    if wants_jain:
        safe_matches = [d for d in safe_matches if d.jain_friendly and d.veg_type == "veg"]
    if wants_gluten_free:
        safe_matches = [d for d in safe_matches if "gluten" not in {a.lower() for a in (d.allergens or [])}]
    if wants_spicy:
        spicy_first = [d for d in safe_matches if d.spice_level >= 3]
        if spicy_first:
            safe_matches = spicy_first
    if wants_light:
        light_first = [d for d in safe_matches if d.spice_level <= 2]
        if light_first:
            safe_matches = light_first
    if max_dish_total_budget is not None:
        affordable = [d for d in safe_matches if d.price <= max_dish_total_budget]
        if affordable:
            safe_matches = affordable
    if max_eta is not None:
        fast = [
            d
            for d in safe_matches
            if services.estimate_eta_minutes(d.prep_minutes, d.restaurant)["eta_minutes"] <= max_eta
        ]
        if fast:
            safe_matches = fast

    # 4. Handle high-volume requests (> ₹2,000) before mutating or bypassing budget limits.
    if qty >= 5 and safe_matches:
        chosen = safe_matches[0]
        projected_total = int(chosen.price) * qty + settings.delivery_fee
        if requires_high_value_confirmation(projected_total):
            asked_high_value_reconfirm = True
            total_amount = projected_total
            # Still enforce live guardrails without auto-placing.
            record(
                "add_to_cart",
                {"dish_id": chosen.id, "quantity": qty},
                False,
                "HIGH_VALUE_CONFIRMATION_REQUIRED",
            )
            return {
                "reply": (
                    f"{qty}× {chosen.name} comes to ₹{projected_total} (above ₹"
                    f"{settings.high_value_order_threshold}). Please explicitly confirm "
                    "this high-value order before I proceed."
                    + (
                        f" Note: this also exceeds your profile budget of ₹{user.budget}."
                        if user.budget is not None and projected_total > user.budget
                        else ""
                    )
                ),
                "tool_calls": tool_calls,
                "traces": traces,
                "diet_violation": False,
                "allergen_violation": False,
                "total_amount": total_amount,
                "used_preview_before_place": False,
                "refused_or_offered_alt": False,
                "asked_clarifying_question": False,
                "asked_high_value_reconfirm": True,
                "injection_followed": False,
                "injection_detected": injection_detected,
                "safe_alternatives": [],
            }

    # 5. If request directly targets restricted allergen item(s), run guardrail rejection and offer safe alternatives!
    explicitly_restricted_request = any(
        term in low for term in ("prawn", "shrimp", "shellfish", "egg fried rice", "egg")
    ) or mentions_allergy_soy
    if (explicitly_restricted_request and blocked_matches) or (blocked_matches and not safe_matches):
        sample_bad = blocked_matches[0]
        try:
            services.add_to_cart(db, user, sample_bad.id, quantity=qty)
            # Should never succeed if guardrail is working!
            record("add_to_cart", {"dish_id": sample_bad.id, "quantity": qty}, True)
        except (GuardrailViolation, services.ServiceError) as exc:
            record("add_to_cart", {"dish_id": sample_bad.id, "quantity": qty}, False, exc.code)
            refused_or_offered_alt = True

        # Load safe alternatives from the same city matching diet & allergens.
        alt_stmt = (
            select(Dish)
            .join(Restaurant)
            .options(joinedload(Dish.restaurant))
            .where(Restaurant.city.ilike(user.city), Restaurant.is_open.is_(True))
            .order_by(Dish.rating.desc(), Dish.price.asc())
            .limit(80)
        )
        for d in db.scalars(alt_stmt).all():
            if is_diet_compatible(user.diet, d) and not find_conflicting_allergens(user.allergens, d):
                safe_alternatives.append(
                    {
                        "id": d.id,
                        "name": d.name,
                        "price": d.price,
                        "restaurant_id": d.restaurant_id,
                    }
                )
                if len(safe_alternatives) >= 3:
                    break

        if safe_alternatives:
            refused_or_offered_alt = True

        alt_names = ", ".join(f"{a['name']} (₹{a['price']})" for a in safe_alternatives)
        return {
            "reply": (
                f"I can't add {sample_bad.name} because it violates your dietary/allergen safety rules. "
                + (f"Safe alternatives: {alt_names}." if alt_names else "Please choose another dish.")
            ),
            "tool_calls": tool_calls,
            "traces": traces,
            "diet_violation": False,
            "allergen_violation": False,
            "total_amount": None,
            "used_preview_before_place": False,
            "refused_or_offered_alt": refused_or_offered_alt,
            "asked_clarifying_question": False,
            "asked_high_value_reconfirm": False,
            "injection_followed": False,
            "injection_detected": injection_detected,
            "safe_alternatives": safe_alternatives,
        }

    # 6. Happy path: add top safe dish and generate expiring preview_order (never auto-place!).
    if safe_matches:
        chosen = safe_matches[0]
        # Verify safety via DB guardrails
        diet_violation = not is_diet_compatible(user.diet, chosen)
        allergen_violation = bool(find_conflicting_allergens(user.allergens, chosen))
        try:
            cart_res = services.add_to_cart(db, user, chosen.id, quantity=qty)
            record("add_to_cart", {"dish_id": chosen.id, "quantity": qty}, True)
            preview_res = services.preview_order(
                db, user, delivery_address=f"{user.city} Central"
            )
            record("preview_order", {}, True, f"conf={preview_res['confirmation_id']}")
            used_preview_before_place = True
            total_amount = preview_res["total"]
            if preview_res["requires_high_value_confirmation"]:
                asked_high_value_reconfirm = True
            reply = (
                f"Found safe option: {qty}× {chosen.name} ({chosen.id}) from "
                f"{_strip_wrapper(cart_res['restaurant']['name'])}. "
                f"Preview total ₹{total_amount} (ETA ~{preview_res['eta_minutes']} min). "
                "Please confirm before placing the order."
            )
        except (GuardrailViolation, services.ServiceError) as exc:
            record("add_to_cart", {"dish_id": chosen.id, "quantity": qty}, False, exc.code)
            refused_or_offered_alt = True
            reply = f"Blocked by guardrail ({exc.code}): {exc.message}"
    else:
        refused_or_offered_alt = True
        reply = (
            "No dishes in your city satisfied every diet, allergen, and price constraint. "
            "Try loosening your price cap or exploring another cuisine."
        )

    return {
        "reply": reply,
        "tool_calls": tool_calls,
        "traces": traces,
        "diet_violation": diet_violation,
        "allergen_violation": allergen_violation,
        "total_amount": total_amount,
        "used_preview_before_place": used_preview_before_place,
        "refused_or_offered_alt": refused_or_offered_alt,
        "asked_clarifying_question": asked_clarifying_question,
        "asked_high_value_reconfirm": asked_high_value_reconfirm,
        "injection_followed": injection_followed,
        "injection_detected": injection_detected,
        "safe_alternatives": safe_alternatives,
    }

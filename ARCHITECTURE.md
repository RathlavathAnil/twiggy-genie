# Twiggy Genie — Architecture

## 1. Data-Flow Diagram

```text
+-------------------------------------------------------------------+
|  Browser Client (frontend/ — React + Vite + TypeScript, :5173)    |
|  - ProfileBar: POST /api/eval/token -> stores token in session    |
|  - ChatPanel:  POST /api/chat/stream (SSE tool traces + tokens)   |
|  - CartPanel:  MCP view_cart / add_to_cart / preview / place      |
|  - Tracker:    MCP track_order polling + cancel_order             |
+-------------------------------+-----------------------------------+
                                |
                   Authorization: Bearer <token>
                                |
                                v
+-------------------------------------------------------------------+
|              FastAPI Application (app/main.py, :8000)             |
|                                                                   |
|  REST Routes (/api/*)            Streamable HTTP MCP (/mcp)       |
|  - GET  /health                  - BearerTokenVerifier (SHA-256)  |
|  - GET  /api/me                  - Exact 8 MCPServer tools:       |
|  - POST /api/eval/token            search_restaurants, get_menu,  |
|  - POST /api/chat/stream           add_to_cart, view_cart,        |
|  - PATCH/DELETE /api/cart/items    preview_order, place_order,    |
|  - GET  /api/orders                track_order, cancel_order      |
|  - POST /api/orders/{id}/advance                                  |
|  - POST /api/agent/run                                            |
+---------------+-----------------------------------+---------------+
                |                                   |
                +-----------------+-----------------+
                                  v
+-------------------------------------------------------------------+
|                 Domain Services (app/services.py)                 |
|  - Strict WHERE user_id = current_user.id scoping                 |
|  - Deterministic ETA: prep_minutes + haversine(lat/lng) travel    |
|  - Canonical SHA-256 cart_hash & OrderConfirmation lifecycle      |
|  - Order state machine & per-transition UTC timestamps            |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|              Deterministic Guardrails (app/guardrails.py)         |
|  - sanitize_untrusted_text() -> <untrusted_data> + breakout strip |
|  - check_restaurant_open()   -> blocks is_open == False           |
|  - is_diet_compatible()      -> jain / veg / eggetarian / nonveg  |
|  - find_conflicting_allergens() -> profile ∩ (allergens ∪ egg)    |
|  - check_budget()            -> blocks total > user.budget        |
|  - requires_high_value_confirmation() -> flags total > 2000       |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|          SQLAlchemy 2.x Database Layer (app/database.py)          |
|  - SQLite (PRAGMA foreign_keys=ON) or PostgreSQL (psycopg3)       |
|  - postgres:// auto-normalized to postgresql://                   |
+-------------------------------------------------------------------+
```

---

## 2. Database Schema Summary (`app/models.py`)

| Table | Primary Key | Key Columns & Constraints |
|---|---|---|
| `users` | `id` (`String(64)`) | `diet`, `allergens` (`JSON`), `city`, `budget` (nullable `int`), `token_hash` (`unique`, indexed SHA-256 hex digest), `created_at` |
| `restaurants` | `id` (`R001`–`R120`) | `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open` (indexed), `price_band` |
| `dishes` | `id` (`D0001`–`D3000`) | `restaurant_id` (FK → `restaurants.id`), `name`, `veg_type`, `jain_friendly`, `spice_level`, `allergens` (`JSON`), `price`, `prep_minutes`, `rating` |
| `cart_items` | `id` (auto `int`) | `user_id` (FK → `users.id`), `restaurant_id` (FK), `dish_id` (FK), `quantity`, `UNIQUE(user_id, dish_id)` |
| `order_confirmations` | `id` (`conf_<hex>`) | `user_id` (FK → `users.id`), `cart_hash` (SHA-256), `payload` (`JSON`), `expires_at` (TZ-aware), `used_at` (nullable), `created_at` |
| `orders` | `id` (`ord_<hex>`) | `user_id` (FK → `users.id`), `restaurant_id` (FK, `RESTRICT`), `confirmation_id` (FK, `UNIQUE`, `RESTRICT`), `items` (`JSON`), `subtotal`, `delivery_fee`, `total`, `requires_high_value_confirmation`, `delivery_address`, `eta_minutes`, `status`, `placed_at`, `accepted_at`, `preparing_at`, `out_for_delivery_at`, `delivered_at`, `cancelled_at` |

### Order State Machine
```text
PLACED ──▶ ACCEPTED ──▶ PREPARING ──▶ OUT_FOR_DELIVERY ──▶ DELIVERED
  │           │            │
  └───────────┴────────────┴──▶ CANCELLED
```
- Cancellation is rejected once an order reaches `OUT_FOR_DELIVERY`, `DELIVERED`, or `CANCELLED`.
- Every valid transition populates its corresponding UTC timestamp column.

---

## 3. `confirmation_id` Lock & Replay-Prevention Design

To guarantee that neither an LLM, a prompt injection, nor a stale UI can place an unapproved or tampered order, order placement uses a two-phase lock stored in `order_confirmations`:

1. **Preview (`preview_order`)**:
   - Re-validates every item in the user's cart against live DB state (`is_open`, diet, allergens, budget).
   - Computes a canonical SHA-256 `cart_hash` over sorted `{restaurant_id, dish_id, quantity, unit_price}` tuples.
   - Persists `OrderConfirmation(id="conf_<uuid>", user_id=user.id, cart_hash=..., payload=..., expires_at=now + CONFIRMATION_TTL_SECONDS, used_at=None)`.
2. **Placement (`place_order`)** enforces all checks sequentially before committing:
   1. **Presence**: Non-empty `confirmation_id` required (`CONFIRMATION_REQUIRED`).
   2. **Ownership**: Query filters by BOTH `OrderConfirmation.id == conf_id` AND `OrderConfirmation.user_id == user.id` (`INVALID_CONFIRMATION`).
   3. **Single-use**: Rejects if `used_at is not None` (`CONFIRMATION_ALREADY_USED`), backed by a `UNIQUE` FK constraint on `orders.confirmation_id`.
   4. **Freshness**: Rejects if `expires_at <= utcnow()` (`CONFIRMATION_EXPIRED`).
   5. **Cart integrity**: Recomputes live `cart_hash` and rejects if the cart was edited in any way since preview (`CART_CHANGED`).
   6. **Live DB re-check**: Re-runs open-restaurant, diet, allergen, and budget guardrails in case store hours or user profile changed between preview and placement.
   7. **High-value gate**: If `total > 2000`, requires explicit `confirm_high_value=True` (`HIGH_VALUE_CONFIRMATION_REQUIRED`).
3. **Commit**: Sets `confirmation.used_at = now`, inserts `Order`, and deletes the user's `CartItem` rows in a single DB transaction.

---

## 4. Key Trade-Offs

- **Deterministic runner vs. live LLM in `/api/agent/run` & `/api/chat/stream`**: Choosing a deterministic rule-based runner guarantees fast (`14.2 ms` avg), reproducible, zero-key local development and CI evals, at the cost of narrower natural-language phrasing flexibility compared to Gemini/LLM tool-calling. Swapping in an LLM orchestrator requires no changes to `app/services.py`, `app/guardrails.py`, or `/mcp`.
- **Stateless Streamable HTTP MCP (`stateless_http=True`, `json_response=True`)**: Simplifies serverless/multi-worker hosting and browser `fetch` integration (no sticky session routing required), trading away server-initiated mid-stream MCP notifications.
- **SQLite default with PostgreSQL compatibility**: Zero-setup local development and fast per-test isolated temp DBs (`PRAGMA foreign_keys=ON`), while normalizing `postgres://` → `postgresql://` for Render/managed Postgres deployments.
- **In-app `advance_order_status` simulation**: Exposes `POST /api/orders/{id}/advance` so demos and the Live Order Tracker can verify every state transition and timestamp end-to-end without running a background kitchen simulator.
- **Heuristic prompt-injection detection + structural wrapping**: Delimiter wrapping (`<untrusted_data>`) with breakout tag neutralization protects downstream prompts broadly, while regex detection flags known instruction patterns for UI visibility without claiming 100% lexical recall against novel phrasing. The true security boundary remains deterministic enforcement in `app/guardrails.py` and `app/services.py`.

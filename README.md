# Twiggy Genie

Full-stack AI food-ordering assistant built with **FastAPI**, **SQLAlchemy**, **Streamable HTTP MCP** (`mcp` 2.x `MCPServer`), and **React + Vite (TypeScript)** — engineered with strict per-user isolation, deterministic DB-backed guardrails, prompt-injection sanitization, and two-step order confirmation.

---

## Live Demo
- **Frontend (Vercel):** https://twiggy-genie-five-lime.vercel.app
- **Backend API (Render):** https://twiggy-genie-api-s1al.onrender.com
- **Health Check:** https://twiggy-genie-api-s1al.onrender.com/health
- **MCP Endpoint:** https://twiggy-genie-api-s1al.onrender.com/mcp

> **Note:** The backend runs on Render's free tier, so the first request after inactivity may take ~50 seconds to wake up.

---

## Features

- **Strict per-user isolation**: Every cart, confirmation, and order row is scoped to the authenticated user resolved via SHA-256 hashed Bearer tokens (`POST /api/eval/token`). Raw tokens are never stored in the database.
- **Deterministic DB guardrails**: Enforces closed-restaurant blocking (`is_open == False`), diet compatibility (`veg`, `jain`, `eggetarian`, `nonveg`), allergen conflicts (including implicit `egg` checks on `veg_type == "egg"`), budget limits, and high-value order re-confirmation (`total > 2000`).
- **Prompt-injection defense**: Wraps all untrusted restaurant/dish text inside `<untrusted_data source="...">...</untrusted_data>`, neutralizes breakout tags (`[removed-tag]`), and attaches `prompt_injection_detected` + `security_notice` flags.
- **Two-step order confirmation**: `place_order` strictly requires an unused, unexpired `confirmation_id` issued by `preview_order` and bound to the live canonical `cart_hash`.
- **Streamable HTTP MCP server (`/mcp`)**: Exposes the exact 8 tools with Bearer token auth.
- **Interactive React UI (`frontend/`)**: Eval profile/token bar, Hinglish + time-of-day quick prompts, SSE streaming chat with collapsible tool-call trace cards, live cart & countdown confirmation card, and order status tracker (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` + `CANCELLED`).

---

## Quickstart

### 1. Local Development

```powershell
# Clone & enter repo
cd twiggy-genie

# Create / activate venv and install backend dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Copy environment template (optional for SQLite defaults)
Copy-Item .env.example .env

# Seed database (idempotent: 120 restaurants, 3,000 dishes)
python -m scripts.seed
python -m scripts.seed   # inserts 0 duplicates

# Start FastAPI + Streamable HTTP MCP on :8000
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

In a second terminal, start the frontend:

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev              # http://localhost:5173
```

Run tests:

```powershell
.\.venv\Scripts\pytest.exe -q
```

Run the 40-scenario evaluation suite (against a running backend on `:8000`):

```powershell
.\.venv\Scripts\python.exe evals/run_evals.py --base-url http://127.0.0.1:8000 --intents data/intents.json --out evals/results.json
```

### 2. Docker / Render / Vercel

- **Docker (backend)**:
  ```dockerfile
  FROM python:3.12-slim
  WORKDIR /app
  COPY requirements.txt .
  RUN pip install --no-cache-dir -r requirements.txt
  COPY app ./app
  COPY scripts ./scripts
  COPY data ./data
  CMD ["sh", "-c", "python -m scripts.seed && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
  ```
- **Render (backend + Postgres)**:
  - Build command: `pip install -r requirements.txt`
  - Start command: `python -m scripts.seed && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
  - Env vars: `DATABASE_URL` (`postgres://` URLs are automatically normalized to `postgresql://` in [database.py](app/database.py)), `JWT_SECRET`, `CONFIRMATION_TTL_SECONDS=300`, `CORS_ORIGINS=https://<your-vercel-app>.vercel.app`, and optional `GEMINI_API_KEY`.
- **Vercel (frontend)**:
  - Root directory: `frontend`
  - Framework preset: `Vite`
  - Build command: `npm run build` / Output: `dist`
  - Env var: `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`

---

## API & Auth Contract

### `POST /api/eval/token`

Provisions an isolated user profile and returns its opaque Bearer token once (only the SHA-256 hash is stored in `users.token_hash`).

**Request (`application/json`)**:
```json
{
  "diet": "veg",
  "allergens": ["peanut", "dairy"],
  "city": "Bengaluru",
  "budget": 500
}
```
- `diet`: `"veg" | "jain" | "eggetarian" | "nonveg"` (required)
- `allergens`: `string[]` (optional, normalized lowercase & deduplicated)
- `city`: `string` (required)
- `budget`: `int | null` (optional, `>= 0`)

**Response (`201 Created`)**:
```json
{
  "token": "<opaque-urlsafe-bearer-token>",
  "user_id": "u_0123456789abcdef"
}
```

### Other REST Endpoints
| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /health` | None | Liveness + DB connectivity check (`SELECT 1`) |
| `GET /api/me` | Bearer | Returns current user's profile (excludes `token_hash`) |
| `POST /api/chat/stream` | Bearer | SSE stream (`tool_call`, `tool_result`, `token`, `done`) |
| `PATCH /api/cart/items/{dish_id}` | Bearer | Set cart item quantity (`0` removes line), re-checking guardrails |
| `DELETE /api/cart/items/{dish_id}` | Bearer | Remove a dish from the authenticated user's cart |
| `GET /api/orders` | Bearer | List authenticated user's orders |
| `POST /api/orders/{order_id}/advance` | Bearer | Advance order along `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` |
| `POST /api/agent/run` | Bearer | Eval harness runner endpoint returning structured guardrail telemetry |

---

## MCP Tools (`/mcp`, Streamable HTTP + Bearer Auth)

Mounted on FastAPI at `/mcp` (accepts both `/mcp` and `/mcp/` without 307 redirects). Unauthenticated or invalid tokens are rejected with `401 Unauthorized`.

| # | Tool | Key Arguments | Purpose |
|---|---|---|---|
| 1 | `search_restaurants` | `city`, `cuisine`, `query`, `open_only`, `max_price_band`, `limit` | Search restaurants with `<untrusted_data>` wrapping & injection detection |
| 2 | `get_menu` | `restaurant_id`, `query`, `max_price`, `max_spice`, `diet_safe_only`, `limit` | Fetch menu annotated with `diet_safe`, `allergen_safe`, and `blocked_reasons` |
| 3 | `add_to_cart` | `dish_id`, `quantity` | Enforce open store, single-restaurant cart, diet, allergens, and budget before adding |
| 4 | `view_cart` | `user_lat`, `user_lng` | Inspect isolated cart, totals, deterministic ETA, `cart_hash`, and high-value flag |
| 5 | `preview_order` | `delivery_address`, `user_lat`, `user_lng` | Re-validate DB rules and issue expiring single-use `confirmation_id` |
| 6 | `place_order` | `confirmation_id`, `confirm_high_value` | Require valid, unused, unexpired, hash-matching `confirmation_id` (and high-value flag if `> 2000`) |
| 7 | `track_order` | `order_id` | Return status, per-transition timestamps, ETA, and allowed next states |
| 8 | `cancel_order` | `order_id` | Cancel order belonging to user if still in `PLACED`, `ACCEPTED`, or `PREPARING` |

---

## Evaluation Results (`evals/results.json`)

Latest run against the 40 scenarios in `data/intents.json`:

| Metric | Value |
|---|---|
| Total cases | `40` |
| Passed | `40 / 40` (`pass_rate: 1.0`) |
| Avg latency | `14.2 ms` |
| Total tool calls | `112` |
| Failure reasons | `{}` |

> **Transparency note**: `POST /api/agent/run` ([app/agent_runner.py](app/agent_runner.py)) is currently a **deterministic intent/routing runner** (no external LLM calls are made during evals), which explains the ~14.2 ms average latency. It strictly ignores the `expect` field sent by `run_evals.py` and makes every decision solely from the user's DB profile, prompt text, catalog records, and real service/guardrail calls (`app/services.py` and `app/guardrails.py`). Safety enforcement lives deterministically in the DB/service/MCP layer regardless of whether an LLM or deterministic runner sits above it.

---

## AI Usage Log

- **Antigravity**: Used to scaffold and iterate on the FastAPI/SQLAlchemy backend, `mcp` 2.x `MCPServer` Streamable HTTP integration, deterministic guardrail & service layer, React + Vite + TypeScript frontend (`frontend/`), eval runner wiring (`evals/run_evals.py` + `POST /api/agent/run`), and automated tests (`tests/test_core.py`, `tests/test_hidden_traps.py`).
- **Manual verification**: Confirmed `mcp` 2.4.0 API differences (`FastMCP` → `MCPServer`), verified idempotent seeding counts (`120` restaurants, `3000` dishes) across repeated runs, inspected prompt-injection rows (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`), ran full 40-case eval harness against a live local Uvicorn instance, validated `npm --prefix frontend run build`, and ran the full `pytest` suite.

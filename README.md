# ⚡ FreelanceBTC — Bitcoin Lightning Marketplace

> AI-powered freelancer marketplace with trustless Lightning micropayments, escrow, and content verification.

```
┌─────────────────────────────────────────────────────────────────────┐
│  FastAPI Backend  ·  React SPA  ·  SQLite/PostgreSQL  ·  Anthropic  │
│  Lightning Network (Demo/Real)  ·  Ed25519 PoW  ·  JWT Auth         │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Architecture

```
freelance_btc/
├── backend/
│   ├── main.py               # FastAPI app factory + lifespan
│   ├── database.py           # Async SQLAlchemy engine
│   ├── models.py             # ORM: User, Skill, Task, Bid, Escrow, Payment
│   ├── schemas.py            # Pydantic v2 request/response schemas
│   ├── routers/
│   │   ├── auth.py           # /api/auth — register, login, profile
│   │   ├── tasks.py          # /api/tasks — CRUD, bids, submit, approve
│   │   └── payments.py       # /api/match, /api/payments — AI match, escrow, tips
│   └── services/
│       ├── auth.py           # JWT + bcrypt
│       ├── lightning.py      # LN abstraction (demo ↔ real LND)
│       ├── ai_matching.py    # Anthropic AI matching + validation
│       └── escrow.py         # Trustless escrow lifecycle
├── frontend/
│   └── index.html            # Hypermodern React SPA (zero build step)
├── seed.py                   # Demo data: 5 users, 8 tasks
├── tests/
│   └── test_api.py           # Pytest async integration tests
├── start.sh                  # One-command bootstrap
└── README.md
```

---

## Quick Start

### 1. Install & Launch

```bash
chmod +x start.sh
./start.sh
```

Or manually:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
python seed.py          # populate demo data
uvicorn backend.main:app --reload --port 8000
```

Open **http://localhost:8000**

### 2. Enable Live AI Matching (Optional)

```bash
export ANTHROPIC_API_KEY=sk-ant-...
uvicorn backend.main:app --reload --port 8000
```

Without the key, the system falls back to **keyword Jaccard matching** — fully functional.

### 3. Enable Real Lightning Node (Optional)

Edit `backend/services/lightning.py`:

```python
DEMO_MODE    = False
LND_ENDPOINT = "https://your-lnd-node:8080"
LND_MACAROON = "your-invoice-macaroon-hex"
```

---

## Demo Credentials

| Role        | Username          | Password    |
|-------------|-------------------|-------------|
| Client      | `alice_ventures`  | `demo1234`  |
| Client      | `bob_labs`        | `demo1234`  |
| Freelancer  | `satoshi_dev`     | `demo1234`  |
| Freelancer  | `ada_codes`       | `demo1234`  |
| Freelancer  | `hal_finney`      | `demo1234`  |

---

## API Reference

Full interactive docs at **http://localhost:8000/api/docs**

### Auth
| Method | Endpoint              | Description              |
|--------|-----------------------|--------------------------|
| POST   | `/api/auth/register`  | Create account           |
| POST   | `/api/auth/login`     | Get JWT token            |
| GET    | `/api/auth/me`        | Current user profile     |
| PUT    | `/api/auth/me`        | Update profile + skills  |

### Tasks
| Method | Endpoint                            | Description                      |
|--------|-------------------------------------|----------------------------------|
| POST   | `/api/tasks`                        | Post task (client only)          |
| GET    | `/api/tasks`                        | List tasks (filterable)          |
| GET    | `/api/tasks/my`                     | My tasks / assignments           |
| GET    | `/api/tasks/{id}`                   | Task detail                      |
| POST   | `/api/tasks/{id}/bids`              | Place bid (freelancer)           |
| GET    | `/api/tasks/{id}/bids`              | List bids (client only)          |
| POST   | `/api/tasks/{id}/bids/{bid}/accept` | Accept bid                       |
| POST   | `/api/tasks/{id}/submit`            | Submit work + AI validation      |
| POST   | `/api/tasks/{id}/approve`           | Approve + release escrow         |
| POST   | `/api/tasks/{id}/dispute`           | File dispute                     |
| GET    | `/api/tasks/{id}/pow-challenge`     | Get PoW challenge                |
| POST   | `/api/tasks/{id}/pow-verify`        | Verify PoW solution              |

### Payments & Escrow
| Method | Endpoint                        | Description                  |
|--------|---------------------------------|------------------------------|
| GET    | `/api/payments/escrow/{task}`   | Escrow status                |
| POST   | `/api/payments/escrow/{task}/fund` | Generate funding invoice  |
| GET    | `/api/payments/history`         | Payment history              |
| POST   | `/api/payments/tip/{task}`      | Send bonus tip               |
| GET    | `/api/payments/stats`           | Platform statistics          |

### AI Matching
| Method | Endpoint               | Description                          |
|--------|------------------------|--------------------------------------|
| GET    | `/api/match/tasks`     | Get AI-ranked task recommendations   |

---

## Payment Flow

```
Client posts task
      │
      ▼
Escrow created (pending)
      │
Client funds escrow ──► Lightning invoice ──► Funds locked
      │
Client accepts bid ──► Task in_progress
      │
Freelancer submits work
      │
AI validates submission ──► quality_score (0–1)
      │
      ├── score ≥ 0.85 ──► Auto-approve ──► Escrow released
      │
      └── score < 0.85 ──► Awaiting client review
                                  │
                    ┌─────────────┼─────────────┐
                    ▼             ▼             ▼
               Approve       Dispute        Refund
           (+ optional tip)  (manual)    (client gets back)
                    │
                    ▼
          Lightning payment sent to freelancer
          Reputation score updated
```

---

## AI Services

### Task Matching (Claude API)
Scores each open task against freelancer skills and bio on a 0–1 scale with a human-readable explanation. Falls back to Jaccard keyword similarity when no API key is set.

### Submission Validation (Claude API)
Reviews submitted work against task requirements. Returns:
- `quality_score` (0–1)
- `feedback` string
- `approved` boolean
- SHA-256 content hash for immutability

### Bid Scoring (Claude API)
Scores cover letter quality, pricing fairness, and delivery commitment.

---

## Proof-of-Work Verification

Tasks can require PoW before submission is accepted:

```python
# Client sets difficulty (1–8 leading hex zeros)
task.requires_pow = True
task.pow_difficulty = 4   # ≈ 65k hashes average

# Freelancer solves: SHA-256(challenge + nonce).startswith("0000")
GET  /api/tasks/{id}/pow-challenge  →  { challenge, difficulty, target_prefix }
POST /api/tasks/{id}/pow-verify     →  { valid: true, hash_result }
```

---

## Production Checklist

- [ ] Set `SECRET_KEY` in `services/auth.py` to a 32+ byte random value
- [ ] Switch `DATABASE_URL` to PostgreSQL (`asyncpg` driver)
- [ ] Set `DEMO_MODE = False` in `services/lightning.py`
- [ ] Configure `LND_ENDPOINT` and `LND_MACAROON`
- [ ] Set `ANTHROPIC_API_KEY` environment variable
- [ ] Add rate limiting (slowapi)
- [ ] Add HTTPS / TLS termination (nginx)
- [ ] Deploy with `gunicorn -k uvicorn.workers.UvicornWorker`

---

## Tech Stack

| Layer       | Technology                                    |
|-------------|-----------------------------------------------|
| Backend     | Python 3.11+, FastAPI, SQLAlchemy 2 (async)   |
| Database    | SQLite (dev) / PostgreSQL (prod)              |
| Auth        | JWT (python-jose) + bcrypt (passlib)          |
| AI          | Anthropic Claude (claude-opus-4)              |
| Lightning   | LND REST API (demo mode included)             |
| Frontend    | React 18 (CDN), Babel standalone              |
| Fonts       | Bebas Neue, Space Mono, Inter                 |
| Crypto      | SHA-256 (hashlib), HMAC, Proof-of-Work        |

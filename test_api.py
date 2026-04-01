"""
tests/test_api.py — Integration tests for FreelanceBTC API.

Run with:
    pytest tests/test_api.py -v

Uses in-memory SQLite (separate from dev DB).
All tests run async against a real FastAPI TestClient.
"""
import json
import pytest
import asyncio
from httpx import AsyncClient, ASGITransport

# ─── TEST DATABASE SETUP ──────────────────────────────────────────────────────

import os
os.environ["FREELANCE_DB"] = "sqlite+aiosqlite:///./test_freelance.db"

# Patch DATABASE_URL before importing app
import backend.database as db_module
db_module.DATABASE_URL = "sqlite+aiosqlite:///./test_freelance.db"
db_module.engine = db_module.create_async_engine(db_module.DATABASE_URL, echo=False)
db_module.AsyncSessionLocal = db_module.async_sessionmaker(
    db_module.engine, expire_on_commit=False, class_=db_module.AsyncSession
)

from backend.main import app


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session", autouse=True)
async def setup_db():
    """Create tables once for the session."""
    from backend.database import init_db
    await init_db()
    yield
    # Cleanup
    import os
    if os.path.exists("./test_freelance.db"):
        os.remove("./test_freelance.db")


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ─── FIXTURES ─────────────────────────────────────────────────────────────────

@pytest.fixture
async def client_user(client):
    """Register + login as a client."""
    await client.post("/api/auth/register", json={
        "username": "test_client", "email": "client@test.btc",
        "password": "testpass123", "role": "client",
        "display_name": "Test Client",
    })
    r = await client.post("/api/auth/login", json={
        "username": "test_client", "password": "testpass123"
    })
    data = r.json()
    return data["access_token"], data["user_id"]


@pytest.fixture
async def freelancer_user(client):
    """Register + login as a freelancer with skills."""
    await client.post("/api/auth/register", json={
        "username": "test_freelancer", "email": "freelancer@test.btc",
        "password": "testpass123", "role": "freelancer",
        "display_name": "Test Freelancer",
    })
    r = await client.post("/api/auth/login", json={
        "username": "test_freelancer", "password": "testpass123"
    })
    data = r.json()
    tok = data["access_token"]
    # Add skills
    await client.put("/api/auth/me", json={
        "bio": "Python + Lightning expert",
        "skills": [{"name": "Python", "level": 5}, {"name": "FastAPI", "level": 4}],
    }, headers={"Authorization": f"Bearer {tok}"})
    return tok, data["user_id"]


# ─── AUTH TESTS ───────────────────────────────────────────────────────────────

class TestAuth:
    async def test_register_client(self, client):
        r = await client.post("/api/auth/register", json={
            "username": "reg_client_1", "email": "rc1@test.btc",
            "password": "pass12345", "role": "client",
        })
        assert r.status_code == 201
        data = r.json()
        assert data["role"] == "client"
        assert data["username"] == "reg_client_1"
        assert "hashed_password" not in data

    async def test_register_freelancer(self, client):
        r = await client.post("/api/auth/register", json={
            "username": "reg_fl_1", "email": "rfl1@test.btc",
            "password": "pass12345", "role": "freelancer",
        })
        assert r.status_code == 201
        assert r.json()["role"] == "freelancer"

    async def test_duplicate_username_rejected(self, client):
        payload = {"username": "dupeuser", "email": "dupe1@test.btc",
                   "password": "pass12345", "role": "client"}
        await client.post("/api/auth/register", json=payload)
        payload["email"] = "dupe2@test.btc"
        r = await client.post("/api/auth/register", json=payload)
        assert r.status_code == 400

    async def test_login_success(self, client):
        await client.post("/api/auth/register", json={
            "username": "logintest", "email": "lt@test.btc",
            "password": "pass12345", "role": "client",
        })
        r = await client.post("/api/auth/login", json={
            "username": "logintest", "password": "pass12345"
        })
        assert r.status_code == 200
        data = r.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    async def test_login_wrong_password(self, client):
        await client.post("/api/auth/register", json={
            "username": "wrongpass", "email": "wp@test.btc",
            "password": "correct123", "role": "client",
        })
        r = await client.post("/api/auth/login", json={
            "username": "wrongpass", "password": "wrong"
        })
        assert r.status_code == 401

    async def test_get_me(self, client, client_user):
        tok, _ = client_user
        r = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200
        assert r.json()["username"] == "test_client"

    async def test_update_profile(self, client, freelancer_user):
        tok, _ = freelancer_user
        r = await client.put("/api/auth/me", json={
            "bio": "Updated bio",
            "lightning_address": "sat@getalby.com",
            "skills": [{"name": "Python", "level": 5}],
        }, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200
        data = r.json()
        assert data["bio"] == "Updated bio"
        assert data["lightning_address"] == "sat@getalby.com"
        assert len(data["skills"]) == 1
        assert data["skills"][0]["name"] == "Python"

    async def test_protected_without_token(self, client):
        r = await client.get("/api/auth/me")
        assert r.status_code == 401


# ─── TASK TESTS ───────────────────────────────────────────────────────────────

class TestTasks:
    async def test_client_can_post_task(self, client, client_user):
        tok, _ = client_user
        r = await client.post("/api/tasks", json={
            "title": "Build a Lightning Wallet",
            "description": "Create a non-custodial Lightning wallet with Python backend, supports BOLT11 and LNURL.",
            "required_skills": ["Python", "Lightning Network"],
            "budget_sats": 50_000,
            "deadline_hours": 72,
        }, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 201
        data = r.json()
        assert data["title"] == "Build a Lightning Wallet"
        assert data["budget_sats"] == 50_000
        assert data["status"] == "open"
        return data["id"]

    async def test_freelancer_cannot_post_task(self, client, freelancer_user):
        tok, _ = freelancer_user
        r = await client.post("/api/tasks", json={
            "title": "Freelancer Task",
            "description": "This should fail because freelancers cannot post tasks.",
            "budget_sats": 10_000,
            "deadline_hours": 24,
        }, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 403

    async def test_list_tasks(self, client, client_user):
        tok, _ = client_user
        await client.post("/api/tasks", json={
            "title": "List Test Task",
            "description": "A task for testing the list endpoint with filtering capabilities.",
            "budget_sats": 25_000,
            "deadline_hours": 48,
        }, headers={"Authorization": f"Bearer {tok}"})
        r = await client.get("/api/tasks?status=open")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    async def test_get_task_by_id(self, client, client_user):
        tok, _ = client_user
        post_r = await client.post("/api/tasks", json={
            "title": "Specific Task",
            "description": "Task to test retrieval by ID with detailed information.",
            "budget_sats": 30_000,
            "deadline_hours": 48,
        }, headers={"Authorization": f"Bearer {tok}"})
        task_id = post_r.json()["id"]
        r = await client.get(f"/api/tasks/{task_id}")
        assert r.status_code == 200
        assert r.json()["id"] == task_id

    async def test_task_not_found(self, client):
        r = await client.get("/api/tasks/nonexistent-id")
        assert r.status_code == 404

    async def test_task_requires_min_budget(self, client, client_user):
        tok, _ = client_user
        r = await client.post("/api/tasks", json={
            "title": "Cheap Task",
            "description": "Below minimum budget threshold test case.",
            "budget_sats": 100,  # Below 1000 minimum
            "deadline_hours": 24,
        }, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 422


# ─── BIDDING TESTS ────────────────────────────────────────────────────────────

class TestBidding:
    @pytest.fixture
    async def task_id(self, client, client_user):
        tok, _ = client_user
        r = await client.post("/api/tasks", json={
            "title": "Bid Test Task",
            "description": "Task specifically for testing the full bidding workflow end-to-end.",
            "required_skills": ["Python", "FastAPI"],
            "budget_sats": 80_000,
            "deadline_hours": 72,
        }, headers={"Authorization": f"Bearer {tok}"})
        return r.json()["id"]

    async def test_freelancer_can_bid(self, client, task_id, freelancer_user):
        tok, _ = freelancer_user
        r = await client.post(f"/api/tasks/{task_id}/bids", json={
            "amount_sats": 75_000,
            "cover_letter": "I am an expert Python developer with extensive FastAPI and Lightning Network experience. I can deliver within 60 hours.",
            "delivery_hours": 60,
        }, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 201
        data = r.json()
        assert data["amount_sats"] == 75_000
        assert data["status"] == "pending"
        assert 0.0 <= data["ai_score"] <= 1.0

    async def test_duplicate_bid_rejected(self, client, task_id, freelancer_user):
        tok, _ = freelancer_user
        bid_payload = {
            "amount_sats": 70_000,
            "cover_letter": "First bid with comprehensive cover letter showing expertise.",
            "delivery_hours": 48,
        }
        await client.post(f"/api/tasks/{task_id}/bids", json=bid_payload,
                          headers={"Authorization": f"Bearer {tok}"})
        r = await client.post(f"/api/tasks/{task_id}/bids", json=bid_payload,
                               headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 400

    async def test_client_cannot_bid(self, client, task_id, client_user):
        tok, _ = client_user
        r = await client.post(f"/api/tasks/{task_id}/bids", json={
            "amount_sats": 50_000,
            "cover_letter": "Client attempting to bid on their own task.",
            "delivery_hours": 24,
        }, headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 403


# ─── FULL WORKFLOW TEST ───────────────────────────────────────────────────────

class TestFullWorkflow:
    """End-to-end: post → bid → accept → submit → approve → payment."""

    async def test_complete_task_lifecycle(self, client):
        # 1. Register client
        await client.post("/api/auth/register", json={
            "username": "wf_client", "email": "wfc@test.btc",
            "password": "pass12345", "role": "client",
        })
        cr = await client.post("/api/auth/login", json={
            "username": "wf_client", "password": "pass12345"
        })
        ctok = cr.json()["access_token"]

        # 2. Register freelancer
        await client.post("/api/auth/register", json={
            "username": "wf_freelancer", "email": "wff@test.btc",
            "password": "pass12345", "role": "freelancer",
        })
        fr = await client.post("/api/auth/login", json={
            "username": "wf_freelancer", "password": "pass12345"
        })
        ftok = fr.json()["access_token"]

        # 3. Add skills
        await client.put("/api/auth/me", json={
            "skills": [{"name": "Python", "level": 4}]
        }, headers={"Authorization": f"Bearer {ftok}"})

        # 4. Post task
        task_r = await client.post("/api/tasks", json={
            "title": "Workflow Test Task",
            "description": "Complete end-to-end workflow test for the lifecycle of a freelance task.",
            "required_skills": ["Python"],
            "budget_sats": 10_000,
            "deadline_hours": 24,
        }, headers={"Authorization": f"Bearer {ctok}"})
        assert task_r.status_code == 201
        task_id = task_r.json()["id"]

        # 5. Check escrow created
        escrow_r = await client.get(f"/api/payments/escrow/{task_id}",
                                     headers={"Authorization": f"Bearer {ctok}"})
        assert escrow_r.status_code == 200
        assert escrow_r.json()["amount_sats"] == 10_000

        # 6. Fund escrow (get invoice)
        inv_r = await client.post(f"/api/payments/escrow/{task_id}/fund",
                                   headers={"Authorization": f"Bearer {ctok}"})
        assert inv_r.status_code == 200
        inv = inv_r.json()
        assert inv["amount_sats"] == 10_000
        assert inv["payment_hash"]
        assert inv["invoice"].startswith("lnbc")

        # 7. Freelancer bids
        bid_r = await client.post(f"/api/tasks/{task_id}/bids", json={
            "amount_sats": 9_500,
            "cover_letter": "Experienced Python developer ready to tackle this task efficiently and professionally.",
            "delivery_hours": 20,
        }, headers={"Authorization": f"Bearer {ftok}"})
        assert bid_r.status_code == 201
        bid_id = bid_r.json()["id"]

        # 8. Client accepts bid
        accept_r = await client.post(f"/api/tasks/{task_id}/bids/{bid_id}/accept",
                                      headers={"Authorization": f"Bearer {ctok}"})
        assert accept_r.status_code == 200
        assert accept_r.json()["status"] == "accepted"

        # 9. Verify task in progress
        task_detail = await client.get(f"/api/tasks/{task_id}")
        assert task_detail.json()["status"] == "in_progress"

        # 10. Freelancer submits work
        submit_r = await client.post(f"/api/tasks/{task_id}/submit", json={
            "submission_text": "I have completed the task as requested. Here is my Python implementation with full test coverage, documentation, and example usage. The code follows PEP 8 standards and includes type hints throughout.",
        }, headers={"Authorization": f"Bearer {ftok}"})
        assert submit_r.status_code == 200
        validation = submit_r.json()
        assert 0.0 <= validation["quality_score"] <= 1.0
        assert validation["content_hash"]
        assert len(validation["content_hash"]) == 64  # SHA-256 hex

        # 11. Client approves + releases payment
        approve_r = await client.post(f"/api/tasks/{task_id}/approve?tip_sats=500",
                                       headers={"Authorization": f"Bearer {ctok}"})
        assert approve_r.status_code == 200
        result = approve_r.json()
        assert result["amount_sats"] >= 10_000
        assert result["preimage"]

        # 12. Verify task completed
        final = await client.get(f"/api/tasks/{task_id}")
        assert final.json()["status"] == "completed"


# ─── PAYMENT TESTS ────────────────────────────────────────────────────────────

class TestPayments:
    async def test_platform_stats(self, client):
        r = await client.get("/api/payments/stats")
        assert r.status_code == 200
        data = r.json()
        assert "total_tasks" in data
        assert "total_users" in data
        assert "total_paid_sats" in data

    async def test_payment_history(self, client, freelancer_user):
        tok, _ = freelancer_user
        r = await client.get("/api/payments/history",
                              headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200
        assert isinstance(r.json(), list)


# ─── AI MATCHING TESTS ────────────────────────────────────────────────────────

class TestAIMatching:
    async def test_match_tasks_freelancer(self, client, freelancer_user, client_user):
        ctok, _ = client_user
        # Post a task for matching
        await client.post("/api/tasks", json={
            "title": "AI Match Test Task",
            "description": "Python and FastAPI development task for testing AI matching algorithm.",
            "required_skills": ["Python", "FastAPI"],
            "budget_sats": 20_000,
            "deadline_hours": 48,
        }, headers={"Authorization": f"Bearer {ctok}"})

        ftok, _ = freelancer_user
        r = await client.get("/api/match/tasks?limit=5",
                              headers={"Authorization": f"Bearer {ftok}"})
        assert r.status_code == 200
        matches = r.json()
        assert isinstance(matches, list)
        # Matches should be sorted descending by score
        if len(matches) > 1:
            scores = [m["score"] for m in matches]
            assert scores == sorted(scores, reverse=True)
        for m in matches:
            assert 0.0 <= m["score"] <= 1.0
            assert m["reason"]
            assert m["budget_sats"] > 0


# ─── POW TESTS ────────────────────────────────────────────────────────────────

class TestProofOfWork:
    async def test_pow_challenge_and_verify(self, client, client_user):
        tok, _ = client_user
        # Post PoW task
        r = await client.post("/api/tasks", json={
            "title": "PoW Required Task",
            "description": "Task requiring proof-of-work verification before submission.",
            "budget_sats": 15_000,
            "deadline_hours": 48,
            "requires_pow": True,
            "pow_difficulty": 1,  # easy for tests
        }, headers={"Authorization": f"Bearer {tok}"})
        task_id = r.json()["id"]

        # Get challenge
        ch_r = await client.get(f"/api/tasks/{task_id}/pow-challenge")
        assert ch_r.status_code == 200
        ch = ch_r.json()
        assert ch["difficulty"] == 1
        assert ch["target_prefix"] == "0"
        assert len(ch["challenge"]) == 32

        # Solve the PoW
        import hashlib
        challenge = ch["challenge"]
        difficulty = ch["difficulty"]
        nonce = 0
        while True:
            h = hashlib.sha256(f"{challenge}{nonce}".encode()).hexdigest()
            if h.startswith("0" * difficulty):
                break
            nonce += 1

        # Verify
        verify_r = await client.post(f"/api/tasks/{task_id}/pow-verify",
                                      json={"challenge": challenge, "nonce": str(nonce), "hash_result": h},
                                      headers={"Authorization": f"Bearer {tok}"})
        assert verify_r.status_code == 200
        result = verify_r.json()
        assert result["valid"] is True

    async def test_invalid_pow_rejected(self, client, client_user):
        tok, _ = client_user
        r = await client.post("/api/tasks", json={
            "title": "PoW Rejection Test",
            "description": "Task to verify that invalid PoW solutions are correctly rejected.",
            "budget_sats": 15_000,
            "deadline_hours": 48,
            "requires_pow": True,
            "pow_difficulty": 4,
        }, headers={"Authorization": f"Bearer {tok}"})
        task_id = r.json()["id"]

        verify_r = await client.post(f"/api/tasks/{task_id}/pow-verify",
                                      json={"challenge": "fakechallenge", "nonce": "1", "hash_result": "aaaa"},
                                      headers={"Authorization": f"Bearer {tok}"})
        assert verify_r.status_code == 200
        assert verify_r.json()["valid"] is False


# ─── UNIT TESTS ───────────────────────────────────────────────────────────────

class TestUnits:
    """Unit tests for service layer without HTTP."""

    def test_sha256_content(self):
        from backend.services.ai_matching import sha256_content
        h = sha256_content("hello world")
        assert len(h) == 64
        assert h == sha256_content("hello world")
        assert h != sha256_content("different")

    def test_pow_verify_valid(self):
        import hashlib
        from backend.services.ai_matching import verify_pow
        challenge = "testchallenge123"
        difficulty = 1
        nonce = 0
        while True:
            h = hashlib.sha256(f"{challenge}{nonce}".encode()).hexdigest()
            if h.startswith("0"):
                break
            nonce += 1
        valid, result = verify_pow(challenge, str(nonce), difficulty)
        assert valid is True
        assert result.startswith("0")

    def test_pow_verify_invalid(self):
        from backend.services.ai_matching import verify_pow
        valid, _ = verify_pow("challenge", "wrong_nonce", 4)
        assert valid is False

    def test_keyword_match_score(self):
        from backend.services.ai_matching import _keyword_match_score
        score = _keyword_match_score(["Python", "FastAPI", "SQL"], ["Python", "FastAPI"])
        assert score > 0.5

        no_match = _keyword_match_score(["Java", "Spring"], ["Python", "FastAPI"])
        assert no_match == 0.0

        empty_required = _keyword_match_score(["Python"], [])
        assert empty_required == 0.5

    def test_sats_formatting(self):
        from backend.services.lightning import sats_to_btc
        assert sats_to_btc(100_000_000) == "1.00000000 BTC"
        assert sats_to_btc(0) == "0.00000000 BTC"

    def test_lightning_demo_invoice(self):
        import asyncio
        from backend.services.lightning import create_invoice, check_invoice_settled
        invoice = asyncio.get_event_loop().run_until_complete(
            create_invoice(10_000, "test memo")
        )
        assert invoice.amount_sats == 10_000
        assert invoice.payment_hash
        assert len(invoice.payment_hash) == 64
        assert invoice.payment_request.startswith("lnbc")

        settled, preimage = asyncio.get_event_loop().run_until_complete(
            check_invoice_settled(invoice.payment_hash)
        )
        assert settled is True
        assert preimage is not None

    def test_hash_password_and_verify(self):
        from backend.services.auth import hash_password, verify_password
        hashed = hash_password("mypassword")
        assert verify_password("mypassword", hashed)
        assert not verify_password("wrong", hashed)

    def test_create_access_token(self):
        from backend.services.auth import create_access_token
        from jose import jwt
        from backend.services.auth import SECRET_KEY, ALGORITHM
        token = create_access_token({"sub": "user_123"})
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        assert payload["sub"] == "user_123"
        assert "exp" in payload

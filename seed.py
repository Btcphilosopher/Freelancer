#!/usr/bin/env python3
"""
seed.py — Populate the database with realistic demo data.

Usage:
    python seed.py

Creates:
  - 2 clients, 3 freelancers
  - 8 tasks with varied budgets and skills
  - Sample bids and one completed task
"""
import asyncio
import json
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from backend.database import AsyncSessionLocal, init_db
from backend.models import User, Skill, Task, Bid, Escrow, Payment, TaskStatus, BidStatus, UserRole, PaymentStatus
from backend.services.auth import hash_password

CLIENTS = [
    {"username": "alice_ventures", "email": "alice@ventures.btc", "display_name": "Alice Ventures",
     "bio": "Building the next generation of Bitcoin infrastructure.", "role": UserRole.client},
    {"username": "bob_labs", "email": "bob@labs.btc", "display_name": "Bob Labs",
     "bio": "DeFi research and development studio.", "role": UserRole.client},
]

FREELANCERS = [
    {"username": "satoshi_dev", "email": "sat@lightning.btc", "display_name": "Satoshi Dev",
     "bio": "Full-stack Bitcoin developer. 5 years Lightning Network experience. LND, CLN, LNBITS.",
     "role": UserRole.freelancer,
     "skills": [("Python", 5), ("Lightning Network", 5), ("FastAPI", 4), ("Bitcoin", 5)]},
    {"username": "ada_codes", "email": "ada@devs.btc", "display_name": "Ada Codes",
     "bio": "React specialist and UX engineer. Web3 frontend architecture.",
     "role": UserRole.freelancer,
     "skills": [("React", 5), ("TypeScript", 4), ("Web3", 4), ("UI/UX", 5)]},
    {"username": "hal_finney", "email": "hal@crypt.btc", "display_name": "Hal Finney",
     "bio": "Cryptography engineer. Zero-knowledge proofs, Schnorr signatures, Taproot.",
     "role": UserRole.freelancer,
     "skills": [("Cryptography", 5), ("Python", 4), ("Rust", 4), ("Bitcoin", 5)]},
]

TASKS = [
    {
        "title": "Build LND Invoice API with Python FastAPI",
        "description": "Create a production-ready REST API that interfaces with LND for invoice generation, payment tracking, and channel management. Must include retry logic, webhook callbacks, and Swagger documentation.",
        "required_skills": ["Python", "FastAPI", "Lightning Network", "LND"],
        "budget_sats": 150_000,
        "deadline_hours": 72,
    },
    {
        "title": "React Dashboard for Lightning Node Analytics",
        "description": "Design and build a dark-themed React dashboard showing real-time channel capacity, payment flows, fee earnings, and routing statistics. Must be mobile-responsive with chart visualizations.",
        "required_skills": ["React", "TypeScript", "UI/UX", "Web3"],
        "budget_sats": 120_000,
        "deadline_hours": 96,
    },
    {
        "title": "Implement Taproot Schnorr Signature Verification",
        "description": "Implement BIP-340 Schnorr signature verification in Python from scratch. Must pass all BIP test vectors, include MuSig2 key aggregation, and produce auditable code with full test coverage.",
        "required_skills": ["Cryptography", "Python", "Bitcoin"],
        "budget_sats": 200_000,
        "deadline_hours": 120,
        "requires_pow": True,
        "pow_difficulty": 4,
    },
    {
        "title": "LNURL-Pay Gateway Integration",
        "description": "Integrate LNURL-pay spec (LUD-06) into existing e-commerce checkout flow. Include callback handling, metadata validation, and success action support.",
        "required_skills": ["Python", "Lightning Network", "FastAPI"],
        "budget_sats": 80_000,
        "deadline_hours": 48,
    },
    {
        "title": "Bitcoin Price Oracle Smart Contract",
        "description": "Build a simple oracle that fetches BTC/USD price from multiple sources and produces a signed aggregate price feed. Include Schnorr attestations for each price point.",
        "required_skills": ["Python", "Cryptography", "Bitcoin"],
        "budget_sats": 95_000,
        "deadline_hours": 60,
    },
    {
        "title": "Web3 Wallet Connect UI Components",
        "description": "Create a reusable React component library for connecting Lightning wallets (WebLN), displaying balances, and initiating payments. Must support Alby, Phoenix, and Zeus.",
        "required_skills": ["React", "TypeScript", "Web3", "UI/UX"],
        "budget_sats": 70_000,
        "deadline_hours": 48,
    },
    {
        "title": "Lightning Watchtower Implementation",
        "description": "Implement a basic Lightning watchtower service in Python that monitors channels for breach transactions and broadcasts justice transactions. Must handle reconnection and state persistence.",
        "required_skills": ["Python", "Bitcoin", "Lightning Network"],
        "budget_sats": 250_000,
        "deadline_hours": 168,
    },
    {
        "title": "Zero-Knowledge Range Proof Library",
        "description": "Implement Bulletproofs range proofs in Python for use in confidential Bitcoin transactions. Include batch verification optimization and full documentation.",
        "required_skills": ["Cryptography", "Python", "Rust"],
        "budget_sats": 300_000,
        "deadline_hours": 240,
        "requires_pow": True,
        "pow_difficulty": 3,
    },
]


async def seed():
    await init_db()
    print("⚡ Seeding FreelanceBTC database...")

    async with AsyncSessionLocal() as db:
        # Create users
        user_map = {}

        for c in CLIENTS:
            u = User(
                username=c["username"],
                email=c["email"],
                hashed_password=hash_password("demo1234"),
                role=c["role"],
                display_name=c["display_name"],
                bio=c["bio"],
                reputation_score=7.5,
            )
            db.add(u)
            await db.flush()
            user_map[c["username"]] = u
            print(f"  ✓ Client: {u.display_name}")

        for f in FREELANCERS:
            u = User(
                username=f["username"],
                email=f["email"],
                hashed_password=hash_password("demo1234"),
                role=f["role"],
                display_name=f["display_name"],
                bio=f["bio"],
                reputation_score=8.0,
                total_earned_sats=250_000,
            )
            db.add(u)
            await db.flush()
            user_map[f["username"]] = u
            for skill_name, level in f["skills"]:
                db.add(Skill(user_id=u.id, name=skill_name, level=level, verified=True))
            print(f"  ✓ Freelancer: {u.display_name}")

        await db.commit()

        # Create tasks
        client1 = user_map["alice_ventures"]
        client2 = user_map["bob_labs"]
        fl1     = user_map["satoshi_dev"]
        fl2     = user_map["ada_codes"]

        task_objs = []
        for i, td in enumerate(TASKS):
            client = client1 if i % 2 == 0 else client2
            t = Task(
                client_id=client.id,
                title=td["title"],
                description=td["description"],
                required_skills=json.dumps(td["required_skills"]),
                budget_sats=td["budget_sats"],
                deadline_hours=td.get("deadline_hours", 48),
                requires_pow=td.get("requires_pow", False),
                pow_difficulty=td.get("pow_difficulty", 4),
            )
            db.add(t)
            await db.flush()

            # Create escrow
            escrow = Escrow(task_id=t.id, amount_sats=t.budget_sats, status=PaymentStatus.held_in_escrow,
                           invoice_hash=f"demo_hash_{t.id[:8]}")
            db.add(escrow)
            task_objs.append(t)
            print(f"  ✓ Task: {t.title[:50]}...")

        # Make first task in-progress with a bid
        t0 = task_objs[0]
        t0.status       = TaskStatus.in_progress
        t0.freelancer_id = fl1.id
        bid = Bid(task_id=t0.id, freelancer_id=fl1.id, amount_sats=140_000,
                  cover_letter="I have 5 years of Lightning Network development experience. I've built LND integrations for 3 production systems. Can deliver within 60 hours.",
                  delivery_hours=60, status=BidStatus.accepted, ai_score=0.92)
        db.add(bid)

        # Make second task completed
        t1 = task_objs[1]
        t1.status        = TaskStatus.completed
        t1.freelancer_id = fl2.id
        t1.submission_text = "Delivered the React dashboard with full dark mode, real-time charts using Recharts, mobile-responsive layout, and WebSocket integration for live updates."
        t1.ai_quality_score = 0.88
        bid2 = Bid(task_id=t1.id, freelancer_id=fl2.id, amount_sats=115_000,
                   cover_letter="React specialist with 4 years Web3 experience. I have an existing Lightning analytics component library I can adapt.",
                   delivery_hours=80, status=BidStatus.accepted, ai_score=0.87)
        db.add(bid2)

        payment = Payment(
            task_id=t1.id, user_id=fl2.id,
            amount_sats=120_000, payment_type="payment",
            status=PaymentStatus.released,
            ln_invoice="lnbc120000n1demo...",
            ln_preimage="demo_preimage_abc123",
            memo="Task completed + 5000 sat tip",
        )
        db.add(payment)
        fl2.total_earned_sats += 120_000
        client2.total_spent_sats += 120_000

        await db.commit()

    print("\n✓ Seed complete!")
    print("\n──── DEMO CREDENTIALS ───────────────────────────────")
    print("  Clients:     alice_ventures / demo1234")
    print("               bob_labs       / demo1234")
    print("  Freelancers: satoshi_dev    / demo1234")
    print("               ada_codes      / demo1234")
    print("               hal_finney     / demo1234")
    print("─────────────────────────────────────────────────────")


if __name__ == "__main__":
    asyncio.run(seed())

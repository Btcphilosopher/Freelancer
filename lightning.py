"""
services/lightning.py — Lightning Network abstraction layer.

DEMO MODE: Generates deterministic mock BOLT11 invoices, simulates payment
flow with instant confirmation. Swap `_backend` to `lnd`, `clightning`, or
`lnbits` for production — all external calls are isolated here.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass
from typing import Optional


# ─── CONFIG ──────────────────────────────────────────────────────────────────

DEMO_MODE       = True   # set False when wiring a real node
DEMO_SECRET_KEY = b"demo_lightning_secret_key_change_in_prod"
LND_ENDPOINT    = os.getenv("LND_ENDPOINT", "https://localhost:8080")
LND_MACAROON    = os.getenv("LND_MACAROON", "")


# ─── DATA CLASSES ─────────────────────────────────────────────────────────────

@dataclass
class Invoice:
    payment_hash: str
    payment_request: str   # BOLT11 string
    amount_sats: int
    memo: str
    expires_at: int        # unix timestamp
    settled: bool = False
    preimage: Optional[str] = None


@dataclass
class PaymentResult:
    success: bool
    preimage: str
    fee_sats: int
    error: Optional[str] = None


# ─── DEMO BACKEND ─────────────────────────────────────────────────────────────

def _demo_generate_invoice(amount_sats: int, memo: str) -> Invoice:
    """Create a deterministic-looking BOLT11 invoice for demo purposes."""
    nonce = secrets.token_hex(16)
    raw   = f"{amount_sats}:{memo}:{nonce}".encode()
    payment_hash = hashlib.sha256(raw).hexdigest()

    # Prefix that mimics mainnet invoice structure (not a real LN invoice)
    # Real integration: call lnd.add_invoice() or lnbits POST /api/v1/payments
    bech32_payload = hashlib.sha256(
        hmac.new(DEMO_SECRET_KEY, raw, hashlib.sha256).digest()
    ).hexdigest()[:60]

    invoice_str = (
        f"lnbc{amount_sats}n1"
        f"pjdemo{bech32_payload}"
        f"0{payment_hash[:20]}"
    )

    return Invoice(
        payment_hash=payment_hash,
        payment_request=invoice_str,
        amount_sats=amount_sats,
        memo=memo,
        expires_at=int(time.time()) + 3600,
    )


def _demo_pay_invoice(payment_request: str) -> PaymentResult:
    """Simulate instant payment settlement."""
    preimage = secrets.token_hex(32)
    return PaymentResult(
        success=True,
        preimage=preimage,
        fee_sats=1,          # 1 sat routing fee in demo
    )


def _demo_check_invoice(payment_hash: str) -> tuple[bool, Optional[str]]:
    """In demo mode every invoice is 'settled' after creation."""
    preimage = hashlib.sha256(payment_hash.encode()).hexdigest()
    return True, preimage


# ─── PRODUCTION STUBS ─────────────────────────────────────────────────────────

async def _lnd_generate_invoice(amount_sats: int, memo: str) -> Invoice:  # pragma: no cover
    """
    Real LND integration — uncomment and configure when ready.
    Requires: httpx, LND_ENDPOINT, LND_MACAROON env vars.
    """
    import httpx
    headers = {"Grpc-Metadata-Macaroon": LND_MACAROON}
    payload = {"value": amount_sats, "memo": memo, "expiry": 3600}
    async with httpx.AsyncClient(verify=False) as client:
        r = await client.post(f"{LND_ENDPOINT}/v1/invoices", json=payload, headers=headers)
        r.raise_for_status()
        data = r.json()
    return Invoice(
        payment_hash=data["r_hash"],
        payment_request=data["payment_request"],
        amount_sats=amount_sats,
        memo=memo,
        expires_at=int(time.time()) + 3600,
    )


# ─── PUBLIC API ───────────────────────────────────────────────────────────────

async def create_invoice(amount_sats: int, memo: str = "") -> Invoice:
    if DEMO_MODE:
        return _demo_generate_invoice(amount_sats, memo)
    return await _lnd_generate_invoice(amount_sats, memo)


async def pay_invoice(payment_request: str) -> PaymentResult:
    if DEMO_MODE:
        return _demo_pay_invoice(payment_request)
    raise NotImplementedError("Wire real LND payment here")


async def check_invoice_settled(payment_hash: str) -> tuple[bool, Optional[str]]:
    """Returns (settled: bool, preimage: str | None)."""
    if DEMO_MODE:
        return _demo_check_invoice(payment_hash)
    raise NotImplementedError("Wire real LND lookup here")


def sats_to_btc(sats: int) -> str:
    return f"{sats / 100_000_000:.8f} BTC"


def sats_to_usd_estimate(sats: int, btc_price_usd: float = 65_000) -> str:
    btc = sats / 1_00_000_000
    return f"${btc * btc_price_usd:.4f}"

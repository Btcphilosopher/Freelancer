"""
services/escrow.py — Trustless escrow lifecycle manager.

Flow:
  1. Client posts task → escrow created (pending)
  2. Client funds escrow → invoice generated, status = held_in_escrow
  3. Freelancer submits → AI validates
  4. Client approves OR auto-approve on high AI score → escrow released → LN payment sent
  5. Dispute path: manual override or time-locked refund
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.models import Escrow, Payment, Task, User, TaskStatus, PaymentStatus
from backend.services import lightning


async def create_escrow(
    task: Task,
    db: AsyncSession,
) -> Escrow:
    """Create a pending escrow record for a task."""
    # Check for existing escrow
    result = await db.execute(select(Escrow).where(Escrow.task_id == task.id))
    existing = result.scalar_one_or_none()
    if existing:
        return existing

    escrow = Escrow(
        task_id=task.id,
        amount_sats=task.budget_sats,
        status=PaymentStatus.pending,
    )
    db.add(escrow)
    await db.commit()
    await db.refresh(escrow)
    return escrow


async def fund_escrow(
    escrow: Escrow,
    db: AsyncSession,
) -> lightning.Invoice:
    """
    Generate a Lightning invoice for escrow funding.
    Client pays this invoice to lock funds.
    """
    invoice = await lightning.create_invoice(
        amount_sats=escrow.amount_sats,
        memo=f"Escrow for task {escrow.task_id[:8]}",
    )

    escrow.invoice_hash = invoice.payment_hash
    escrow.status       = PaymentStatus.held_in_escrow
    escrow.locked_at    = datetime.utcnow()
    await db.commit()
    return invoice


async def release_escrow(
    escrow: Escrow,
    task: Task,
    freelancer: User,
    db: AsyncSession,
    tip_sats: int = 0,
) -> Payment:
    """
    Release escrowed funds + optional tip to freelancer via Lightning.
    Marks task as completed.
    """
    total_sats = escrow.amount_sats + tip_sats

    # Generate payout invoice to freelancer's lightning address
    # In production: fetch LNURL-pay from freelancer.lightning_address
    payout_invoice = await lightning.create_invoice(
        amount_sats=total_sats,
        memo=f"Payment for task {task.id[:8]}",
    )
    result = await lightning.pay_invoice(payout_invoice.payment_request)

    # Record payment
    payment = Payment(
        task_id=task.id,
        user_id=freelancer.id,
        amount_sats=total_sats,
        payment_type="payment" if tip_sats == 0 else "payment+tip",
        status=PaymentStatus.released,
        ln_invoice=payout_invoice.payment_request,
        ln_preimage=result.preimage,
        memo=f"Task completed. Tip: {tip_sats} sats." if tip_sats else "Task completed.",
    )
    db.add(payment)

    # Update escrow
    escrow.status      = PaymentStatus.released
    escrow.preimage    = result.preimage
    escrow.released_at = datetime.utcnow()

    # Update task
    task.status   = TaskStatus.completed
    task.tip_sats = tip_sats

    # Update freelancer earnings
    freelancer.total_earned_sats += total_sats

    await db.commit()
    await db.refresh(payment)
    return payment


async def refund_escrow(
    escrow: Escrow,
    task: Task,
    client: User,
    db: AsyncSession,
) -> None:
    """Refund escrowed funds to client (dispute resolution / cancellation)."""
    escrow.status = PaymentStatus.refunded
    task.status   = TaskStatus.cancelled

    payment = Payment(
        task_id=task.id,
        user_id=client.id,
        amount_sats=escrow.amount_sats,
        payment_type="refund",
        status=PaymentStatus.refunded,
        memo="Escrow refunded.",
    )
    db.add(payment)
    await db.commit()


async def get_escrow_status(task_id: str, db: AsyncSession) -> Optional[Escrow]:
    result = await db.execute(select(Escrow).where(Escrow.task_id == task_id))
    return result.scalar_one_or_none()

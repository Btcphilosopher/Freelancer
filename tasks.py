"""
routers/tasks.py — Task CRUD, bidding, submission, and approval.
"""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from backend.database import get_db
from backend.models import Task, Bid, User, Skill, TaskStatus, BidStatus, UserRole
from backend.schemas import (
    TaskCreate, TaskOut, TaskSubmit, BidCreate, BidOut,
    ValidationResult, PowChallenge, PowSolution,
)
from backend.services.auth import get_current_user
from backend.services import ai_matching, escrow as escrow_svc

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

async def _attach_bid_count(task: Task, db: AsyncSession) -> int:
    result = await db.execute(select(func.count()).where(Bid.task_id == task.id))
    return result.scalar() or 0


# ─────────────────────────────────────────────────────────────────────────────
# TASK CRUD
# ─────────────────────────────────────────────────────────────────────────────

@router.post("", response_model=TaskOut, status_code=201)
async def create_task(
    payload: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.role != UserRole.client:
        raise HTTPException(403, "Only clients can post tasks")

    task = Task(
        client_id=current_user.id,
        title=payload.title,
        description=payload.description,
        required_skills=json.dumps(payload.required_skills),
        budget_sats=payload.budget_sats,
        deadline_hours=payload.deadline_hours,
        requires_pow=payload.requires_pow,
        pow_difficulty=payload.pow_difficulty,
    )
    db.add(task)
    await db.flush()

    # Create escrow placeholder
    await escrow_svc.create_escrow(task, db)
    await db.commit()
    await db.refresh(task)
    task.bid_count = 0
    return task


@router.get("", response_model=list[TaskOut])
async def list_tasks(
    status: Optional[str] = Query(None),
    skill: Optional[str] = Query(None),
    min_budget: Optional[int] = Query(None),
    max_budget: Optional[int] = Query(None),
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
):
    q = select(Task)
    if status:
        q = q.where(Task.status == status)
    if skill:
        q = q.where(Task.required_skills.contains(skill))
    if min_budget:
        q = q.where(Task.budget_sats >= min_budget)
    if max_budget:
        q = q.where(Task.budget_sats <= max_budget)
    q = q.order_by(Task.created_at.desc()).limit(limit)

    result = await db.execute(q)
    tasks  = result.scalars().all()
    for t in tasks:
        t.bid_count = await _attach_bid_count(t, db)
    return tasks


@router.get("/my", response_model=list[TaskOut])
async def my_tasks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Tasks posted by client or assigned to freelancer."""
    if current_user.role == UserRole.client:
        q = select(Task).where(Task.client_id == current_user.id)
    else:
        q = select(Task).where(Task.freelancer_id == current_user.id)

    result = await db.execute(q.order_by(Task.created_at.desc()))
    tasks  = result.scalars().all()
    for t in tasks:
        t.bid_count = await _attach_bid_count(t, db)
    return tasks


@router.get("/{task_id}", response_model=TaskOut)
async def get_task(task_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Task).where(Task.id == task_id))
    task   = result.scalar_one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")
    task.bid_count = await _attach_bid_count(task, db)
    return task


# ─────────────────────────────────────────────────────────────────────────────
# BIDDING
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{task_id}/bids", response_model=BidOut, status_code=201)
async def place_bid(
    task_id: str,
    payload: BidCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.role != UserRole.freelancer:
        raise HTTPException(403, "Only freelancers can bid")

    task_result = await db.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")
    if task.status != TaskStatus.open:
        raise HTTPException(400, "Task is not open for bidding")

    # Check for existing bid
    existing = await db.execute(
        select(Bid).where(Bid.task_id == task_id, Bid.freelancer_id == current_user.id)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(400, "You have already bid on this task")

    # AI-score the bid
    ai_score = await ai_matching.score_bid(
        task_title=task.title,
        cover_letter=payload.cover_letter,
        amount_sats=payload.amount_sats,
        budget_sats=task.budget_sats,
        delivery_hours=payload.delivery_hours,
    )

    bid = Bid(
        task_id=task_id,
        freelancer_id=current_user.id,
        amount_sats=payload.amount_sats,
        cover_letter=payload.cover_letter,
        delivery_hours=payload.delivery_hours,
        ai_score=ai_score,
    )
    db.add(bid)
    await db.commit()
    await db.refresh(bid)
    return bid


@router.get("/{task_id}/bids", response_model=list[BidOut])
async def list_bids(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task_result = await db.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")
    if task.client_id != current_user.id and current_user.role != UserRole.client:
        raise HTTPException(403, "Unauthorized")

    result = await db.execute(
        select(Bid).where(Bid.task_id == task_id).order_by(Bid.ai_score.desc())
    )
    return result.scalars().all()


@router.post("/{task_id}/bids/{bid_id}/accept", response_model=BidOut)
async def accept_bid(
    task_id: str,
    bid_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task_result = await db.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    if not task or task.client_id != current_user.id:
        raise HTTPException(403, "Unauthorized")

    bid_result = await db.execute(select(Bid).where(Bid.id == bid_id, Bid.task_id == task_id))
    bid = bid_result.scalar_one_or_none()
    if not bid:
        raise HTTPException(404, "Bid not found")

    bid.status       = BidStatus.accepted
    task.status      = TaskStatus.in_progress
    task.freelancer_id = bid.freelancer_id

    # Reject other bids
    other_bids = await db.execute(
        select(Bid).where(Bid.task_id == task_id, Bid.id != bid_id)
    )
    for b in other_bids.scalars():
        b.status = BidStatus.rejected

    await db.commit()
    await db.refresh(bid)
    return bid


# ─────────────────────────────────────────────────────────────────────────────
# SUBMISSION & APPROVAL
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{task_id}/submit", response_model=ValidationResult)
async def submit_task(
    task_id: str,
    payload: TaskSubmit,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Task).where(Task.id == task_id))
    task   = result.scalar_one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")
    if task.freelancer_id != current_user.id:
        raise HTTPException(403, "You are not assigned to this task")
    if task.status != TaskStatus.in_progress:
        raise HTTPException(400, "Task is not in progress")

    content_hash = ai_matching.sha256_content(payload.submission_text)
    score, feedback, approved = await ai_matching.validate_submission(
        task_title=task.title,
        task_description=task.description,
        submission_text=payload.submission_text,
    )

    task.submission_text  = payload.submission_text
    task.submission_hash  = content_hash
    task.ai_quality_score = score
    task.status           = TaskStatus.submitted

    # Auto-approve if AI score is very high (≥ 0.85)
    if approved and score >= 0.85:
        task.status = TaskStatus.completed

    await db.commit()

    return ValidationResult(
        task_id=task_id,
        quality_score=score,
        feedback=feedback,
        approved=approved,
        content_hash=content_hash,
    )


@router.post("/{task_id}/approve")
async def approve_task(
    task_id: str,
    tip_sats: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Client manually approves submission and releases escrow."""
    task_result = await db.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    if not task or task.client_id != current_user.id:
        raise HTTPException(403, "Unauthorized")
    if task.status not in (TaskStatus.submitted, TaskStatus.in_progress):
        raise HTTPException(400, f"Task status is {task.status}")

    freelancer_result = await db.execute(select(User).where(User.id == task.freelancer_id))
    freelancer = freelancer_result.scalar_one_or_none()
    if not freelancer:
        raise HTTPException(400, "No freelancer assigned")

    escrow = await escrow_svc.get_escrow_status(task_id, db)
    if not escrow:
        raise HTTPException(400, "No escrow found")

    payment = await escrow_svc.release_escrow(escrow, task, freelancer, db, tip_sats)

    # Bump reputation
    freelancer.reputation_score = min(10.0, freelancer.reputation_score + 0.1)
    current_user.total_spent_sats += escrow.amount_sats + tip_sats
    await db.commit()

    return {
        "message": "Payment released",
        "payment_id": payment.id,
        "amount_sats": payment.amount_sats,
        "preimage": payment.ln_preimage,
    }


@router.post("/{task_id}/dispute")
async def dispute_task(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    task_result = await db.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    if not task or (task.client_id != current_user.id and task.freelancer_id != current_user.id):
        raise HTTPException(403, "Unauthorized")

    task.status = TaskStatus.disputed
    await db.commit()
    return {"message": "Dispute filed. Manual review initiated."}


# ─────────────────────────────────────────────────────────────────────────────
# PROOF OF WORK
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{task_id}/pow-challenge", response_model=PowChallenge)
async def get_pow_challenge(task_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Task).where(Task.id == task_id))
    task   = result.scalar_one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")
    if not task.requires_pow:
        raise HTTPException(400, "This task does not require PoW")

    challenge, target = ai_matching.generate_pow_challenge(task_id, task.pow_difficulty)
    return PowChallenge(challenge=challenge, difficulty=task.pow_difficulty, target_prefix=target)


@router.post("/{task_id}/pow-verify")
async def verify_pow_solution(
    task_id: str,
    solution: PowSolution,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Task).where(Task.id == task_id))
    task   = result.scalar_one_or_none()
    if not task:
        raise HTTPException(404, "Task not found")

    valid, hash_result = ai_matching.verify_pow(
        solution.challenge, solution.nonce, task.pow_difficulty
    )
    return {"valid": valid, "hash_result": hash_result, "difficulty": task.pow_difficulty}

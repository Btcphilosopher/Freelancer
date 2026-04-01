"""
models.py — ORM models for freelancers, clients, tasks, bids, payments, escrow.
"""
import uuid
from datetime import datetime
from sqlalchemy import (
    String, Text, Float, Integer, Boolean, DateTime,
    ForeignKey, Enum as SAEnum
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
import enum

from backend.database import Base


def gen_id() -> str:
    return str(uuid.uuid4())


class UserRole(str, enum.Enum):
    freelancer = "freelancer"
    client = "client"


class TaskStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    submitted = "submitted"
    completed = "completed"
    disputed = "disputed"
    cancelled = "cancelled"


class BidStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    rejected = "rejected"
    withdrawn = "withdrawn"


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    held_in_escrow = "held_in_escrow"
    released = "released"
    refunded = "refunded"


# ─────────────────────────────────────────────────────────────────────────────
# USERS
# ─────────────────────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id:              Mapped[str]      = mapped_column(String, primary_key=True, default=gen_id)
    username:        Mapped[str]      = mapped_column(String(64), unique=True, index=True, nullable=False)
    email:           Mapped[str]      = mapped_column(String(128), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str]      = mapped_column(String, nullable=False)
    role:            Mapped[UserRole] = mapped_column(SAEnum(UserRole), nullable=False)
    display_name:    Mapped[str]      = mapped_column(String(128), default="")
    bio:             Mapped[str]      = mapped_column(Text, default="")
    avatar_url:      Mapped[str]      = mapped_column(String, default="")
    lightning_address: Mapped[str]   = mapped_column(String, default="")  # LNURL or node pubkey
    reputation_score:  Mapped[float] = mapped_column(Float, default=5.0)
    total_earned_sats: Mapped[int]   = mapped_column(Integer, default=0)
    total_spent_sats:  Mapped[int]   = mapped_column(Integer, default=0)
    is_active:         Mapped[bool]  = mapped_column(Boolean, default=True)
    created_at:        Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    skills:    Mapped[list["Skill"]]   = relationship("Skill", back_populates="user", cascade="all, delete-orphan", lazy="selectin")
    tasks:     Mapped[list["Task"]]    = relationship("Task", foreign_keys="Task.client_id", back_populates="client", lazy="noload")
    bids:      Mapped[list["Bid"]]     = relationship("Bid", back_populates="freelancer", lazy="noload")
    payments:  Mapped[list["Payment"]] = relationship("Payment", back_populates="user", lazy="noload")


class Skill(Base):
    __tablename__ = "skills"

    id:         Mapped[str] = mapped_column(String, primary_key=True, default=gen_id)
    user_id:    Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False)
    name:       Mapped[str] = mapped_column(String(64), nullable=False)
    level:      Mapped[int] = mapped_column(Integer, default=3)   # 1–5
    verified:   Mapped[bool] = mapped_column(Boolean, default=False)

    user: Mapped["User"] = relationship("User", back_populates="skills")


# ─────────────────────────────────────────────────────────────────────────────
# TASKS
# ─────────────────────────────────────────────────────────────────────────────

class Task(Base):
    __tablename__ = "tasks"

    id:              Mapped[str]        = mapped_column(String, primary_key=True, default=gen_id)
    client_id:       Mapped[str]        = mapped_column(String, ForeignKey("users.id"), nullable=False)
    freelancer_id:   Mapped[str | None] = mapped_column(String, ForeignKey("users.id"), nullable=True)
    title:           Mapped[str]        = mapped_column(String(256), nullable=False)
    description:     Mapped[str]        = mapped_column(Text, nullable=False)
    required_skills: Mapped[str]        = mapped_column(Text, default="")   # JSON list of skill names
    budget_sats:     Mapped[int]        = mapped_column(Integer, nullable=False)
    status:          Mapped[TaskStatus] = mapped_column(SAEnum(TaskStatus), default=TaskStatus.open)
    deadline_hours:  Mapped[int]        = mapped_column(Integer, default=48)
    ai_match_score:  Mapped[float]      = mapped_column(Float, default=0.0)
    submission_text: Mapped[str]        = mapped_column(Text, default="")
    submission_hash: Mapped[str]        = mapped_column(String, default="")   # SHA-256 of submission
    ai_quality_score: Mapped[float]     = mapped_column(Float, default=0.0)
    tip_sats:        Mapped[int]        = mapped_column(Integer, default=0)
    requires_pow:    Mapped[bool]       = mapped_column(Boolean, default=False)
    pow_difficulty:  Mapped[int]        = mapped_column(Integer, default=4)   # leading zero bits
    created_at:      Mapped[datetime]   = mapped_column(DateTime, default=datetime.utcnow)
    updated_at:      Mapped[datetime]   = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    client:     Mapped["User"]      = relationship("User", foreign_keys=[client_id], back_populates="tasks", lazy="noload")
    freelancer: Mapped["User | None"] = relationship("User", foreign_keys=[freelancer_id], lazy="noload")
    bids:       Mapped[list["Bid"]] = relationship("Bid", back_populates="task", cascade="all, delete-orphan", lazy="noload")
    escrow:     Mapped["Escrow | None"] = relationship("Escrow", back_populates="task", uselist=False, lazy="noload")
    payments:   Mapped[list["Payment"]] = relationship("Payment", back_populates="task", lazy="noload")


# ─────────────────────────────────────────────────────────────────────────────
# BIDS
# ─────────────────────────────────────────────────────────────────────────────

class Bid(Base):
    __tablename__ = "bids"

    id:            Mapped[str]       = mapped_column(String, primary_key=True, default=gen_id)
    task_id:       Mapped[str]       = mapped_column(String, ForeignKey("tasks.id"), nullable=False)
    freelancer_id: Mapped[str]       = mapped_column(String, ForeignKey("users.id"), nullable=False)
    amount_sats:   Mapped[int]       = mapped_column(Integer, nullable=False)
    cover_letter:  Mapped[str]       = mapped_column(Text, default="")
    delivery_hours: Mapped[int]      = mapped_column(Integer, default=24)
    status:        Mapped[BidStatus] = mapped_column(SAEnum(BidStatus), default=BidStatus.pending)
    ai_score:      Mapped[float]     = mapped_column(Float, default=0.0)   # bid quality AI score
    created_at:    Mapped[datetime]  = mapped_column(DateTime, default=datetime.utcnow)

    task:       Mapped["Task"] = relationship("Task", back_populates="bids")
    freelancer: Mapped["User"] = relationship("User", back_populates="bids")


# ─────────────────────────────────────────────────────────────────────────────
# ESCROW & PAYMENTS
# ─────────────────────────────────────────────────────────────────────────────

class Escrow(Base):
    __tablename__ = "escrows"

    id:           Mapped[str]           = mapped_column(String, primary_key=True, default=gen_id)
    task_id:      Mapped[str]           = mapped_column(String, ForeignKey("tasks.id"), unique=True, nullable=False)
    amount_sats:  Mapped[int]           = mapped_column(Integer, nullable=False)
    status:       Mapped[PaymentStatus] = mapped_column(SAEnum(PaymentStatus), default=PaymentStatus.pending)
    invoice_hash: Mapped[str]           = mapped_column(String, default="")   # LN payment hash
    preimage:     Mapped[str]           = mapped_column(String, default="")   # LN preimage on release
    locked_at:    Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    released_at:  Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    task: Mapped["Task"] = relationship("Task", back_populates="escrow")


class Payment(Base):
    __tablename__ = "payments"

    id:           Mapped[str]           = mapped_column(String, primary_key=True, default=gen_id)
    task_id:      Mapped[str]           = mapped_column(String, ForeignKey("tasks.id"), nullable=False)
    user_id:      Mapped[str]           = mapped_column(String, ForeignKey("users.id"), nullable=False)
    amount_sats:  Mapped[int]           = mapped_column(Integer, nullable=False)
    payment_type: Mapped[str]           = mapped_column(String(32), default="payment")  # payment | tip | bonus
    status:       Mapped[PaymentStatus] = mapped_column(SAEnum(PaymentStatus), default=PaymentStatus.pending)
    ln_invoice:   Mapped[str]           = mapped_column(Text, default="")
    ln_preimage:  Mapped[str]           = mapped_column(String, default="")
    memo:         Mapped[str]           = mapped_column(String, default="")
    created_at:   Mapped[datetime]      = mapped_column(DateTime, default=datetime.utcnow)

    task: Mapped["Task"] = relationship("Task", back_populates="payments")
    user: Mapped["User"] = relationship("User", back_populates="payments")

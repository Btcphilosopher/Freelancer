"""
services/ai_matching.py — AI-powered task recommendation and submission validation.

Uses Anthropic Claude via the API for:
  1. Freelancer ↔ task matching with scored explanations
  2. Submission quality scoring and feedback
  3. Bid quality scoring

Falls back to deterministic keyword scoring when ANTHROPIC_API_KEY is absent.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Optional

import httpx

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_URL     = "https://api.anthropic.com/v1/messages"
MODEL             = "claude-opus-4-20250514"


# ─────────────────────────────────────────────────────────────────────────────
# LOW-LEVEL ANTHROPIC CALL
# ─────────────────────────────────────────────────────────────────────────────

async def _call_claude(system: str, user: str, max_tokens: int = 512) -> str:
    """Async call to Anthropic Messages API. Returns raw text content."""
    if not ANTHROPIC_API_KEY:
        return ""   # triggers fallback

    headers = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(ANTHROPIC_URL, headers=headers, json=body)
        r.raise_for_status()
        data = r.json()
        return data["content"][0]["text"]


# ─────────────────────────────────────────────────────────────────────────────
# TASK ↔ FREELANCER MATCHING
# ─────────────────────────────────────────────────────────────────────────────

def _keyword_match_score(freelancer_skills: list[str], required_skills: list[str]) -> float:
    """Deterministic fallback: Jaccard similarity of skill sets."""
    fs = {s.lower().strip() for s in freelancer_skills}
    rs = {s.lower().strip() for s in required_skills}
    if not rs:
        return 0.5
    intersection = fs & rs
    union        = fs | rs
    return len(intersection) / len(union)


async def score_task_match(
    freelancer_skills: list[str],
    freelancer_bio: str,
    task_title: str,
    task_description: str,
    required_skills: list[str],
) -> tuple[float, str]:
    """
    Returns (score 0–1, reason string).
    Uses Claude when key is present, otherwise keyword fallback.
    """
    system = (
        "You are an expert freelancer marketplace AI. "
        "Score how well a freelancer matches a task on a scale 0.0 to 1.0. "
        "Respond ONLY with valid JSON: {\"score\": <float>, \"reason\": <str>}"
    )
    user = (
        f"Freelancer skills: {freelancer_skills}\n"
        f"Freelancer bio: {freelancer_bio[:300]}\n\n"
        f"Task title: {task_title}\n"
        f"Task description: {task_description[:500]}\n"
        f"Required skills: {required_skills}\n\n"
        "Score the match and give a 1-2 sentence reason."
    )

    raw = await _call_claude(system, user)
    if raw:
        try:
            # Strip markdown fences if present
            clean = re.sub(r"```json|```", "", raw).strip()
            data  = json.loads(clean)
            score = float(data.get("score", 0.5))
            reason = str(data.get("reason", ""))
            return max(0.0, min(1.0, score)), reason
        except (json.JSONDecodeError, KeyError, ValueError):
            pass

    # Fallback
    score = _keyword_match_score(freelancer_skills, required_skills)
    matched = set(s.lower() for s in freelancer_skills) & set(s.lower() for s in required_skills)
    reason = (
        f"Keyword match: {len(matched)}/{len(required_skills)} required skills matched."
        if required_skills else "No specific skills required."
    )
    return score, reason


# ─────────────────────────────────────────────────────────────────────────────
# SUBMISSION QUALITY VALIDATION
# ─────────────────────────────────────────────────────────────────────────────

async def validate_submission(
    task_title: str,
    task_description: str,
    submission_text: str,
) -> tuple[float, str, bool]:
    """
    Returns (quality_score 0–1, feedback str, approved bool).
    approved = True if quality_score >= 0.6
    """
    system = (
        "You are a quality reviewer for a freelance marketplace. "
        "Evaluate task submissions for relevance, completeness, and quality. "
        "Respond ONLY with valid JSON: "
        "{\"score\": <float 0-1>, \"feedback\": <str>, \"approved\": <bool>}"
    )
    user = (
        f"Task: {task_title}\n"
        f"Requirements: {task_description[:600]}\n\n"
        f"Submission:\n{submission_text[:1000]}\n\n"
        "Score the submission quality. approved=true if score >= 0.6."
    )

    raw = await _call_claude(system, user, max_tokens=512)
    if raw:
        try:
            clean = re.sub(r"```json|```", "", raw).strip()
            data  = json.loads(clean)
            score    = float(max(0.0, min(1.0, data.get("score", 0.5))))
            feedback = str(data.get("feedback", ""))
            approved = bool(data.get("approved", score >= 0.6))
            return score, feedback, approved
        except (json.JSONDecodeError, KeyError, ValueError):
            pass

    # Fallback: length-based heuristic
    word_count = len(submission_text.split())
    score = min(1.0, word_count / 200)
    feedback = (
        f"Submission contains {word_count} words. "
        "AI validation unavailable — manual review recommended."
    )
    return score, feedback, score >= 0.6


# ─────────────────────────────────────────────────────────────────────────────
# BID QUALITY SCORING
# ─────────────────────────────────────────────────────────────────────────────

async def score_bid(
    task_title: str,
    cover_letter: str,
    amount_sats: int,
    budget_sats: int,
    delivery_hours: int,
) -> float:
    """Score bid quality (0–1). Higher = better fit."""
    system = (
        "You are an expert at evaluating freelancer bids. "
        "Score 0.0 to 1.0. Respond ONLY with a JSON float: {\"score\": <float>}"
    )
    user = (
        f"Task: {task_title}\n"
        f"Bid amount: {amount_sats} sats (budget: {budget_sats} sats)\n"
        f"Delivery: {delivery_hours}h\n"
        f"Cover letter: {cover_letter[:400]}\n"
        "Evaluate: relevance, professionalism, pricing fairness."
    )

    raw = await _call_claude(system, user, max_tokens=100)
    if raw:
        try:
            clean = re.sub(r"```json|```", "", raw).strip()
            data  = json.loads(clean)
            return float(max(0.0, min(1.0, data.get("score", 0.5))))
        except (json.JSONDecodeError, KeyError, ValueError):
            pass

    # Fallback: price ratio heuristic
    ratio = amount_sats / max(budget_sats, 1)
    price_score = 1.0 - abs(ratio - 0.9)        # 90% of budget = ideal
    letter_score = min(1.0, len(cover_letter.split()) / 80)
    return max(0.0, min(1.0, (price_score + letter_score) / 2))


# ─────────────────────────────────────────────────────────────────────────────
# CONTENT HASH (PoW / Verification)
# ─────────────────────────────────────────────────────────────────────────────

def sha256_content(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def verify_pow(challenge: str, nonce: str, difficulty: int) -> tuple[bool, str]:
    """
    Verify a proof-of-work solution.
    Hash = SHA-256(challenge + nonce). Must have `difficulty` leading zero hex chars.
    """
    combined   = f"{challenge}{nonce}"
    hash_result = hashlib.sha256(combined.encode()).hexdigest()
    target     = "0" * difficulty
    valid      = hash_result.startswith(target)
    return valid, hash_result


def generate_pow_challenge(task_id: str, difficulty: int) -> tuple[str, str]:
    """Returns (challenge_string, target_prefix)."""
    challenge = hashlib.sha256(f"{task_id}{os.urandom(8).hex()}".encode()).hexdigest()[:32]
    target    = "0" * difficulty
    return challenge, target

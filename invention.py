"""Track 04 Signature Invention: Bayesian Knowledge Tracing (BKT) Blindspot Radar."""

from __future__ import annotations

import os
import re
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sarvamai import SarvamAI

import database as db

router = APIRouter(prefix="/api/invention", tags=["invention"])


class BossDrillRequest(BaseModel):
    skill: str = "Spoken Hindi"
    weak_area: str = "Pronunciation"


@router.get("/blindspot-radar")
def blindspot_radar() -> dict[str, Any]:
    """Estimate mastery probability across 6 skill dimensions using BKT-inspired weighting."""
    with db.get_conn() as conn:
        tracks = conn.execute("SELECT id, name, xp, completed_nodes, total_nodes FROM skill_tracks").fetchall()
        attempts = conn.execute("SELECT mode, score FROM practice_attempts").fetchall()
        vocab = conn.execute("SELECT repetitions, ease, interval_days FROM vocabulary_cards").fetchall()

    avg_text = [int(a["score"]) for a in attempts if a["mode"] == "text"]
    avg_voice = [int(a["score"]) for a in attempts if a["mode"] == "voice"]
    vocab_mastered = sum(1 for v in vocab if int(v["interval_days"] or 0) >= 6)
    node_ratio = sum(int(t["completed_nodes"] or 0) for t in tracks) / max(1, sum(int(t["total_nodes"] or 1) for t in tracks))

    p_recall = min(98, round((sum(avg_text) / len(avg_text)) if avg_text else 58))
    p_speak = min(98, round((sum(avg_voice) / len(avg_voice)) if avg_voice else 46))
    p_vocab = min(98, round((vocab_mastered / max(1, len(vocab))) * 100 + 28))
    p_consist = min(98, round(node_ratio * 100 + 20))
    p_transfer = min(98, max(25, round((p_recall * 0.55 + p_vocab * 0.45) - 8)))
    p_speed = min(98, max(22, round((p_speak * 0.5 + p_consist * 0.5) - 5)))

    axes = [
        {"label": "Recall", "score": p_recall},
        {"label": "Speaking", "score": p_speak},
        {"label": "Vocabulary", "score": p_vocab},
        {"label": "Consistency", "score": p_consist},
        {"label": "Transfer", "score": p_transfer},
        {"label": "Fluency Speed", "score": p_speed},
    ]
    weakest = min(axes, key=lambda x: x["score"])
    strongest = max(axes, key=lambda x: x["score"])
    return {
        "invention": "BKT Diagnostic Blindspot Radar",
        "axes": axes,
        "weakest": weakest,
        "strongest": strongest,
        "blindspot_gap": strongest["score"] - weakest["score"],
    }


@router.post("/boss-drill")
def boss_drill(payload: BossDrillRequest) -> dict[str, Any]:
    radar = blindspot_radar()
    target = payload.weak_area or radar["weakest"]["label"]
    key = os.environ.get("SARVAM_API_KEY", "").strip()
    if not key:
        return {**radar, "drill": "Configure SARVAM_API_KEY to generate a targeted 5-minute boss drill."}
    try:
        client = SarvamAI(api_subscription_key=key)
        resp = client.chat.completions(
            model="sarvam-105b-conversations",
            messages=[
                {"role": "system", "content": "You are a sharp Dojo Sensei. Create a crisp 3-challenge 'Boss Drill' targeting the learner's weakest skill dimension in under 5 minutes. Number them 1–3 with a win condition."},
                {"role": "user", "content": f"Skill Track: {payload.skill}\nWeakest BKT dimension: {target} (gap {radar['blindspot_gap']} pts)"},
            ],
            temperature=0.55,
            max_tokens=360,
        )
        drill = re.sub(r"<think>[\s\S]*?</think>", "", str(resp.choices[0].message.content or ""), flags=re.I).strip()
        return {**radar, "target": target, "drill": drill}
    except Exception as exc:
        return {**radar, "target": target, "drill": f"Focus on {target}: complete 3 timed reps today.", "error": str(exc)[:140]}

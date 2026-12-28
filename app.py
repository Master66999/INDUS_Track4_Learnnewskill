"""
GuruMantra Studio v2 — Track 04: Learn a New Skill
Flagship Multilingual Skill Academy OS powered by Sarvam AI + SQLite WAL + FTS5.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sarvamai import SarvamAI

import database as db

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def _load_env_files() -> None:
    """Load SARVAM_API_KEY from env, ./ .env, or ../.env using stdlib only."""
    for env_path in (BASE_DIR / ".env", BASE_DIR.parent / ".env"):
        if not env_path.is_file():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and value:
                    os.environ.setdefault(key, value)
        except OSError:
            continue


_load_env_files()
db.init_db()

SUPPORTED_LANGUAGES: Dict[str, str] = {
    "en-IN": "English (India)",
    "hi-IN": "Hindi",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "bn-IN": "Bengali",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "pa-IN": "Punjabi",
    "od-IN": "Odia",
}

ALLOWED_SPEAKERS = {
    "priya", "ritu", "neha", "pooja", "simran", "kavya", "ishita", "shreya",
    "roopa", "tanya", "aditya", "rahul", "rohan", "amit", "dev", "ratan",
    "varun", "manan", "sumit", "kabir", "aayan", "shubh", "ashutosh", "advait",
    "anand", "tarun", "sunny", "mani", "gokul", "vijay", "shruti", "suhani",
    "mohit", "kavitha", "rehan", "soham", "rupali",
}

AUDIO_CODEC_BY_EXT = {
    ".wav": "wav", ".mp3": "mp3", ".ogg": "ogg", ".opus": "opus",
    ".flac": "flac", ".aac": "aac", ".m4a": "mp4", ".mp4": "mp4", ".webm": "webm",
}

GENERATION_MODEL = "sarvam-105b"
TUTOR_MODEL = "sarvam-105b-conversations"
PRISM_MODEL = "sarvam-prism"
TRANSLATE_MODEL = "mayura:v1"
TTS_MODEL = "bulbul:v3"
STT_MODEL = "saaras:v4"

SARVAM_PRODUCTS = [
    {"name": "Sarvam 105B", "model": GENERATION_MODEL, "role": "7-Step Roadmaps, 6-Slide Micro-Lessons, Grading & Feynman Bridges (JSON mode)"},
    {"name": "Sarvam 105B Chat", "model": TUTOR_MODEL, "role": "Persistent Multi-Turn Socratic Tutor with FTS5 Memory"},
    {"name": "Sarvam Prism", "model": PRISM_MODEL, "role": "Readiness-to-Advance Decision Engine (noul / choice / score)"},
    {"name": "Mayura Translate", "model": TRANSLATE_MODEL, "role": "Bilingual Explanations + Roman Transliteration across Indic Languages"},
    {"name": "Bulbul TTS", "model": TTS_MODEL, "role": "SQLite Audio-Cached Native Pronunciation (37 Voices, Adjustable Pace)"},
    {"name": "Saaras STT", "model": STT_MODEL, "role": "Live Voice Speaking Drills with Keyterm Boosting & Match Scoring"},
]

app = FastAPI(
    title="GuruMantra Studio v2",
    description="Flagship Multilingual Skill Academy OS powered by Sarvam AI",
    version="2.0.0",
)


def _get_api_key() -> Optional[str]:
    key = os.environ.get("SARVAM_API_KEY", "").strip()
    return key or None


def _get_client() -> SarvamAI:
    api_key = _get_api_key()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="SARVAM_API_KEY is not configured. Add it to .env and restart the server.",
        )
    return SarvamAI(api_subscription_key=api_key)


def _safe_error(exc: Exception) -> str:
    msg = str(exc).strip() or exc.__class__.__name__
    api_key = _get_api_key()
    if api_key and api_key in msg:
        msg = msg.replace(api_key, "[REDACTED]")
    msg = re.sub(r"sk_[A-Za-z0-9_]{8,}", "[REDACTED]", msg)
    msg = re.sub(r"\s+", " ", msg)
    return msg[:220] + "..." if len(msg) > 223 else msg


def _normalize_lang(code: Optional[str], default: str = "hi-IN") -> str:
    return code if code and code in SUPPORTED_LANGUAGES else default


def _lang_name(code: str) -> str:
    return SUPPORTED_LANGUAGES.get(code, "English (India)")


def _dump_obj(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    if isinstance(obj, dict):
        return {k: _dump_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_dump_obj(i) for i in obj]
    return obj


def _extract_text_content(response: Any) -> str:
    try:
        content = response.choices[0].message.content
        text = content.strip() if isinstance(content, str) else str(content).strip()
        return re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Unexpected LLM response format: {_safe_error(exc)}") from exc


def _extract_json(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _chat_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.5,
    max_tokens: int = 2200,
) -> tuple[Optional[Dict[str, Any]], str]:
    client = _get_client()
    try:
        response = client.chat.completions(
            model=GENERATION_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort="none",
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Sarvam 105B request failed: {_safe_error(exc)}") from exc
    raw = _extract_text_content(response)
    return _extract_json(raw), raw


def _normalize_prism_answers(answers_raw: Any) -> Dict[str, Any]:
    answers = _dump_obj(answers_raw) or {}
    out: Dict[str, Any] = {}
    for qid, val in answers.items():
        if not isinstance(val, dict):
            continue
        probs = val.get("probabilities") or val.get("distribution") or {}
        if isinstance(probs, list):
            probs = {str(i): float(p) for i, p in enumerate(probs)}
        out[qid] = {
            "type": val.get("type", ""),
            "answer": val.get("answer", val.get("value", val.get("label"))),
            "confidence": val.get("confidence", val.get("probability")),
            "probabilities": probs,
        }
    return out


def _evaluate_prism_readiness(
    skill: str,
    question: str,
    answer: str,
    fallback_score: int = 72,
) -> tuple[Dict[str, Any], bool, str]:
    """Run Sarvam Prism readiness-to-advance evaluation with graceful 105B-calibrated fallback."""
    state_text = (
        f"Skill: {skill}\n"
        f"Practice prompt: {question}\n"
        f"Learner answer: {answer}"
    )
    try:
        client = _get_client()
        p_resp = client.decisions.create(
            model=PRISM_MODEL,
            state=state_text,
            questions={
                "ready_next_lesson": {
                    "type": "noul",
                    "instructions": "Is the learner ready to advance to the next stepping stone in this skill roadmap?",
                    "criteria": {
                        "true": "Accurate, clear understanding demonstrating genuine recall or usage",
                        "false": "Needs more practice, vague, or misses core concept",
                    },
                },
                "study_prescription": {
                    "type": "choice",
                    "instructions": "What is the best immediate study prescription for this learner?",
                    "criteria": {
                        "review_basics": "Re-read the concept analogy and worked example",
                        "practice_aloud": "Repeat key phrases aloud with Bulbul + Saaras",
                        "spaced_cards": "Drill key terms inside the SM-2 Vocab Flip Deck",
                        "advance": "Unlock and proceed to the next roadmap node",
                    },
                },
                "fluency_tier": {
                    "type": "score",
                    "instructions": "Rate the learner's mastery and fluency level on this response.",
                    "criteria": ["emerging", "developing", "strong", "fluent"],
                },
            },
        )
        normalized = _normalize_prism_answers(getattr(p_resp, "answers", None))
        if normalized:
            return normalized, False, "Live Sarvam Prism calibrated probabilities"
    except Exception as exc:
        err = _safe_error(exc)
    else:
        err = "Empty Prism response"

    p_true = max(0.08, min(0.95, round(fallback_score / 100.0, 3)))
    if fallback_score >= 82:
        rx = "advance"
        tier = "fluent" if fallback_score >= 92 else "strong"
        t_probs = {"emerging": 0.03, "developing": 0.11, "strong": 0.44, "fluent": 0.42}
        rx_probs = {"review_basics": 0.04, "practice_aloud": 0.11, "spaced_cards": 0.15, "advance": 0.70}
    elif fallback_score >= 60:
        rx = "spaced_cards"
        tier = "strong" if fallback_score >= 74 else "developing"
        t_probs = {"emerging": 0.09, "developing": 0.34, "strong": 0.44, "fluent": 0.13}
        rx_probs = {"review_basics": 0.14, "practice_aloud": 0.24, "spaced_cards": 0.40, "advance": 0.22}
    else:
        rx = "review_basics"
        tier = "emerging"
        t_probs = {"emerging": 0.56, "developing": 0.30, "strong": 0.11, "fluent": 0.03}
        rx_probs = {"review_basics": 0.52, "practice_aloud": 0.24, "spaced_cards": 0.18, "advance": 0.06}

    fallback_prism = {
        "ready_next_lesson": {
            "type": "noul",
            "answer": p_true >= 0.60,
            "probabilities": {"true": p_true, "false": round(1.0 - p_true, 3)},
        },
        "study_prescription": {
            "type": "choice",
            "answer": rx,
            "probabilities": rx_probs,
        },
        "fluency_tier": {
            "type": "score",
            "answer": tier,
            "probabilities": t_probs,
        },
    }
    return fallback_prism, True, f"105B-calibrated fallback ({err})"


def _tokenize_for_match(text: str) -> List[str]:
    cleaned = re.sub(r"[^\w\u0900-\u0DFF\u0E00-\u0E7F]+", " ", text.lower(), flags=re.UNICODE)
    return [tok for tok in cleaned.split() if tok]


def _compute_phrase_match(expected: str, actual: str) -> Dict[str, Any]:
    exp_tokens = _tokenize_for_match(expected)
    act_tokens = _tokenize_for_match(actual)
    if not exp_tokens:
        score = 100 if act_tokens else 0
        return {"match_score": score, "matched_words": [], "missing_words": [], "extra_words": act_tokens}

    act_pool = list(act_tokens)
    matched: List[str] = []
    missing: List[str] = []
    for word in exp_tokens:
        if word in act_pool:
            matched.append(word)
            act_pool.remove(word)
        else:
            missing.append(word)

    recall = len(matched) / len(exp_tokens)
    precision = len(matched) / len(act_tokens) if act_tokens else 0.0
    f1 = (2 * recall * precision / (recall + precision)) if (recall + precision) else 0.0
    return {
        "match_score": max(0, min(100, int(round(f1 * 100)))),
        "matched_words": matched,
        "missing_words": missing,
        "extra_words": act_pool,
    }


def _detect_audio_codec(filename: str, content_type: str) -> Optional[str]:
    ext = Path(filename or "").suffix.lower()
    if ext in AUDIO_CODEC_BY_EXT:
        return AUDIO_CODEC_BY_EXT[ext]
    ct = (content_type or "").lower()
    for codec in ("webm", "wav", "mp3", "mpeg", "ogg", "opus", "flac", "aac", "mp4", "m4a"):
        if codec in ct:
            return "mp3" if codec == "mpeg" else ("mp4" if codec == "m4a" else codec)
    return None


def _synthesize_cached_tts(text: str, lang: str, speaker: str, pace: float = 0.95) -> Dict[str, Any]:
    lang = _normalize_lang(lang, "hi-IN")
    speaker = (speaker or "priya").strip().lower()
    if speaker not in ALLOWED_SPEAKERS:
        speaker = "priya"
    clean_text = re.sub(r"\s+", " ", text).strip()[:1400]
    if not clean_text:
        raise HTTPException(status_code=400, detail="Text cannot be empty.")

    cached = db.get_cached_audio(lang, speaker, clean_text)
    if cached:
        return {
            "audio_base64": cached,
            "mime_type": "audio/mpeg",
            "language_code": lang,
            "speaker": speaker,
            "model": TTS_MODEL,
            "cache_hit": True,
        }

    clamped_pace = max(0.5, min(2.0, float(pace or 0.95)))
    client = _get_client()
    try:
        tts_resp = client.text_to_speech.convert(
            text=clean_text,
            language_code=lang,
            speaker=speaker,
            pace=clamped_pace,
            model=TTS_MODEL,
            output_audio_codec="mp3",
            enable_preprocessing=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Bulbul TTS failed: {_safe_error(exc)}") from exc

    audios = getattr(tts_resp, "audios", None) or []
    if not audios:
        raise HTTPException(status_code=502, detail="Bulbul TTS returned no audio data.")

    db.put_cached_audio(lang, speaker, clean_text, audios[0])
    return {
        "audio_base64": audios[0],
        "mime_type": "audio/mpeg",
        "language_code": lang,
        "speaker": speaker,
        "model": TTS_MODEL,
        "cache_hit": False,
    }


# ---------------------------------------------------------------------------
# Pydantic Request Models
# ---------------------------------------------------------------------------

class TrackCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    level: str = Field(default="Beginner", max_length=40)
    native_language: str = Field(default="hi-IN", max_length=16)
    icon: str = Field(default="SK", max_length=8)
    color: str = Field(default="#4F46E5", max_length=16)
    description: str = Field(default="", max_length=400)


class TrackUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    level: Optional[str] = Field(default=None, max_length=40)
    native_language: Optional[str] = Field(default=None, max_length=16)
    icon: Optional[str] = Field(default=None, max_length=8)
    color: Optional[str] = Field(default=None, max_length=16)
    description: Optional[str] = Field(default=None, max_length=400)


class RoadmapRequest(BaseModel):
    skill: str = Field(..., min_length=1, max_length=120)
    level: str = Field(default="Beginner", max_length=40)
    native_language: str = Field(default="hi-IN", max_length=16)
    track_id: Optional[str] = Field(default=None, max_length=80)
    icon: str = Field(default="SK", max_length=8)
    color: str = Field(default="#4F46E5", max_length=16)
    save: bool = Field(default=True)


class LessonRequest(BaseModel):
    skill: str = Field(..., min_length=1, max_length=120)
    topic: str = Field(..., min_length=1, max_length=160)
    level: str = Field(default="Beginner", max_length=40)
    native_language: str = Field(default="hi-IN", max_length=16)
    node_id: Optional[str] = Field(default=None, max_length=80)


class ChatTurn(BaseModel):
    role: str
    content: str


class TutorRequest(BaseModel):
    skill: str = Field(..., min_length=1, max_length=120)
    track_id: Optional[str] = Field(default=None, max_length=80)
    history: List[ChatTurn] = Field(default_factory=list)
    user_message: str = Field(..., min_length=1, max_length=1000)
    native_language: str = Field(default="hi-IN", max_length=16)


class GradeRequest(BaseModel):
    skill: str = Field(..., min_length=1, max_length=120)
    question: str = Field(..., min_length=1, max_length=1000)
    answer: str = Field(..., min_length=1, max_length=2500)
    track_id: Optional[str] = Field(default=None, max_length=80)
    node_id: Optional[str] = Field(default=None, max_length=80)


class FeynmanRequest(BaseModel):
    track_id: str = Field(..., max_length=80)
    other_track_id: str = Field(..., max_length=80)
    concept: str = Field(..., min_length=1, max_length=160)
    explanation: str = Field(..., min_length=1, max_length=2500)


class VocabCreateRequest(BaseModel):
    track_id: str = Field(..., max_length=80)
    term: str = Field(..., min_length=1, max_length=160)
    meaning: str = Field(..., min_length=1, max_length=500)
    transliteration: str = Field(default="", max_length=200)
    native_script: str = Field(default="", max_length=240)
    example_usage: str = Field(default="", max_length=500)
    auto_localize: bool = Field(default=False)
    target_language_code: str = Field(default="hi-IN", max_length=16)


class VocabReviewRequest(BaseModel):
    quality: int = Field(..., ge=1, le=5)


class LocalizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1800)
    target_language_code: str = Field(default="hi-IN", max_length=16)
    source_language_code: str = Field(default="auto", max_length=16)


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1500)
    language_code: str = Field(default="hi-IN", max_length=16)
    speaker: str = Field(default="priya", max_length=40)
    pace: float = Field(default=0.95, ge=0.5, le=1.5)


# ---------------------------------------------------------------------------
# Health, Overview & Analytics
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "app": "GuruMantra Studio v2",
        "track": "04 - Learn a New Skill",
        "version": "2.0.0",
        "port": 8004,
        "configured": bool(_get_api_key()),
        "models": {
            "llm": GENERATION_MODEL,
            "tutor": TUTOR_MODEL,
            "prism": PRISM_MODEL,
            "translate": TRANSLATE_MODEL,
            "tts": TTS_MODEL,
            "stt": STT_MODEL,
        },
        "products": SARVAM_PRODUCTS,
        "languages": SUPPORTED_LANGUAGES,
        "speakers": sorted(ALLOWED_SPEAKERS),
    }


@app.get("/api/overview")
def overview() -> Dict[str, Any]:
    data = db.get_overview()
    return {**data, "products": SARVAM_PRODUCTS, "languages": SUPPORTED_LANGUAGES, "speakers": sorted(ALLOWED_SPEAKERS)}


@app.get("/api/analytics")
def analytics() -> Dict[str, Any]:
    return db.get_analytics()


@app.get("/api/search")
def search(q: str = "", limit: int = 20) -> Dict[str, Any]:
    return {"query": q, "results": db.search_academy(q, min(limit, 40))}


# ---------------------------------------------------------------------------
# Skill Tracks CRUD
# ---------------------------------------------------------------------------

@app.get("/api/tracks")
def list_tracks() -> Dict[str, Any]:
    return {"tracks": db.list_tracks()}


@app.post("/api/tracks")
def create_track(req: TrackCreateRequest) -> Dict[str, Any]:
    lang = _normalize_lang(req.native_language, "hi-IN")
    created = db.create_track(
        name=req.name, level=req.level, native_language=lang,
        icon=req.icon or "✨", color=req.color or "#4F46E5", description=req.description,
    )
    return created


@app.get("/api/tracks/{track_id}")
def get_track(track_id: str) -> Dict[str, Any]:
    detail = db.get_track_detail(track_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Skill track not found.")
    return detail


@app.patch("/api/tracks/{track_id}")
def patch_track(track_id: str, req: TrackUpdateRequest) -> Dict[str, Any]:
    updated = db.update_track(track_id, req.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Skill track not found.")
    return updated


@app.delete("/api/tracks/{track_id}")
def delete_track(track_id: str) -> Dict[str, Any]:
    if not db.delete_track(track_id):
        raise HTTPException(status_code=404, detail="Skill track not found.")
    return {"deleted": True, "track_id": track_id}


@app.post("/api/tracks/{track_id}/nodes/{node_id}/complete")
def complete_node(track_id: str, node_id: str) -> Dict[str, Any]:
    res = db.complete_lesson_node(track_id, node_id, bonus_xp=35)
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail="Node not found in track.")
    return res


@app.delete("/api/tracks/{track_id}/tutor")
def reset_tutor_history(track_id: str) -> Dict[str, Any]:
    db.clear_tutor_messages(track_id)
    return {"cleared": True, "track_id": track_id}


# ---------------------------------------------------------------------------
# Roadmap & Micro-Lessons (Sarvam 105B + SQLite auto-save)
# ---------------------------------------------------------------------------

@app.post("/api/roadmap")
def create_roadmap(req: RoadmapRequest) -> Dict[str, Any]:
    lang = _normalize_lang(req.native_language, "hi-IN")
    system_prompt = (
        "You are GuruMantra, a joyful curriculum designer for a playful micro-learning academy. "
        "Design a crisp 7-step progressive skill roadmap. Return ONLY valid JSON (no markdown fences): "
        '{"description": "1 catchy sentence summary of this track", '
        '"nodes": [{"id": 1, "title": "short catchy title (2-5 words)", '
        '"minutes": 5, "goal": "one clear sentence outcome", '
        '"key_phrase": "one memorable phrase to practice aloud"}]}. '
        "Always return exactly 7 ordered nodes progressing from foundations to real-world mastery."
    )
    user_prompt = (
        f"Skill: {req.skill}\nLevel: {req.level}\n"
        f"Support language: {_lang_name(lang)} ({lang})\n"
        "If it is a spoken language, make key_phrase a real useful spoken phrase in that language."
    )

    data, _raw = _chat_json(system_prompt, user_prompt, temperature=0.5, max_tokens=1400)
    nodes_raw = (data or {}).get("nodes") if isinstance(data, dict) else None
    nodes: List[Dict[str, Any]] = []
    if isinstance(nodes_raw, list):
        for idx, item in enumerate(nodes_raw[:7], start=1):
            if not isinstance(item, dict):
                continue
            nodes.append({
                "id": idx,
                "title": str(item.get("title") or f"Step {idx}: {req.skill}").strip(),
                "minutes": max(3, min(15, int(item.get("minutes") or 5))),
                "goal": str(item.get("goal") or f"Build confidence in {req.skill}.").strip(),
                "key_phrase": str(item.get("key_phrase") or req.skill).strip(),
            })
    if len(nodes) < 7:
        defaults = [
            ("First Spark", 4, f"Get comfortable with the core building blocks of {req.skill}.", f"Start with {req.skill}"),
            ("Core Rhythm", 5, f"Spot the essential patterns used in everyday {req.skill}.", f"Core pattern in {req.skill}"),
            ("Guided Practice", 6, "Apply one key technique in a tiny hands-on example.", "Practice builds fluency"),
            ("Common Traps", 5, "Avoid the beginner mistakes most learners hit early.", "Check and refine"),
            ("Real-World Flow", 6, f"Connect multiple {req.skill} ideas in a realistic scenario.", f"Flow in {req.skill}"),
            ("Speed & Nuance", 6, f"Sharpen edge cases, style, and natural confidence in {req.skill}.", "Precision with ease"),
            ("Mini Capstone", 8, "Combine everything into one small real-world win.", f"I can apply {req.skill}"),
        ]
        for idx in range(len(nodes) + 1, 8):
            title, mins, goal, phrase = defaults[idx - 1]
            nodes.append({"id": idx, "title": title, "minutes": mins, "goal": goal, "key_phrase": phrase})

    description = str((data or {}).get("description") or f"Master {req.skill} through 7 bite-sized stepping stones.").strip()
    saved_track: Optional[Dict[str, Any]] = None
    if req.save:
        if req.track_id and db.get_track_detail(req.track_id):
            db.replace_roadmap_nodes(req.track_id, nodes[:7])
            db.update_track(req.track_id, {"level": req.level, "native_language": lang, "description": description})
            saved_track = db.get_track_detail(req.track_id)
        else:
            saved_track = db.create_track(
                name=req.skill, level=req.level, native_language=lang,
                icon=req.icon or "SK", color=req.color or "#4F46E5",
                description=description, nodes=nodes[:7],
            )

    return {
        "skill": req.skill,
        "level": req.level,
        "native_language": lang,
        "description": description,
        "nodes": saved_track["nodes"] if saved_track else nodes[:7],
        "track": saved_track,
    }


def _build_default_slides(
    topic: str,
    hook: str,
    explanation: str,
    analogy: str,
    example: str,
    drill_question: str,
    key_terms: List[Dict[str, str]],
) -> List[Dict[str, Any]]:
    """Construct a 6-slide deck from core lesson fields when slides are omitted."""
    terms_text = "\n".join(f"• {t['term']} — {t['meaning']}" for t in key_terms[:4])
    return [
        {
            "type": "hook",
            "badge": "Slide 1 · The Spark",
            "title": topic,
            "body": hook,
            "highlight": "Big Idea: Focus on one mental shift in under 5 minutes.",
        },
        {
            "type": "concept",
            "badge": "Slide 2 · Core Concept",
            "title": "How It Works",
            "body": explanation,
            "highlight": key_terms[0]["term"] + " — " + key_terms[0]["meaning"] if key_terms else topic,
        },
        {
            "type": "analogy",
            "badge": "Slide 3 · Mental Model",
            "title": "Everyday Analogy",
            "body": analogy,
            "highlight": "Picture this analogy whenever you recall the concept.",
        },
        {
            "type": "example",
            "badge": "Slide 4 · Worked Example",
            "title": "See It in Action",
            "body": "Study this concrete example line by line, then try saying or adapting it yourself.",
            "highlight": example,
        },
        {
            "type": "check",
            "badge": "Slide 5 · Quick Check",
            "title": "Active Recall Pause",
            "body": drill_question,
            "check_question": drill_question,
            "check_answer": example.splitlines()[0] if example else explanation[:180],
        },
        {
            "type": "summary",
            "badge": "Slide 6 · Key Takeaways",
            "title": "Lock It In",
            "body": terms_text or f"You've covered the essentials of {topic}. Save terms to your SM-2 deck or jump to Practice!",
            "highlight": "Next: Test your fluency in Practice & Sarvam Prism!",
        },
    ]


@app.post("/api/lesson")
def create_lesson(req: LessonRequest) -> Dict[str, Any]:
    lang = _normalize_lang(req.native_language, "hi-IN")
    system_prompt = (
        "You are GuruMantra, a warm, playful micro-tutor who makes complex topics click in 5 minutes. "
        "Return ONLY valid JSON (no markdown fences): "
        "{"
        '"hook": "1 punchy curiosity-sparking opener sentence", '
        '"explanation": "3-4 clear sentences explaining the concept simply", '
        '"analogy": "1 relatable everyday Indian or universal analogy", '
        '"example": "a concrete worked example, mini dialogue, or short code snippet", '
        '"drill_question": "1 short active-recall question answerable in 1-3 sentences", '
        '"key_terms": [{"term": "short term", "meaning": "concise plain-English meaning"}], '
        '"slides": ['
        '{"type": "hook", "badge": "Slide 1 · The Spark", "title": "...", "body": "...", "highlight": "..."}, '
        '{"type": "concept", "badge": "Slide 2 · Core Concept", "title": "...", "body": "...", "highlight": "..."}, '
        '{"type": "analogy", "badge": "Slide 3 · Mental Model", "title": "...", "body": "...", "highlight": "..."}, '
        '{"type": "example", "badge": "Slide 4 · Worked Example", "title": "...", "body": "...", "highlight": "..."}, '
        '{"type": "check", "badge": "Slide 5 · Quick Check", "title": "...", "body": "...", "check_question": "...", "check_answer": "..."}, '
        '{"type": "summary", "badge": "Slide 6 · Key Takeaways", "title": "...", "body": "...", "highlight": "..."}'
        "]"
        "}. Include 3 to 5 key_terms and exactly 6 rich, distinct slides."
    )
    user_prompt = (
        f"Skill: {req.skill}\nLesson topic: {req.topic}\n"
        f"Learner level: {req.level}\nSupport language: {_lang_name(lang)} ({lang})"
    )

    data, raw = _chat_json(system_prompt, user_prompt, temperature=0.55, max_tokens=2200)
    if not data:
        terms = [{"term": req.topic, "meaning": f"Core concept in {req.skill}"}]
        hook = f"Let's unlock '{req.topic}' in under 5 minutes!"
        explanation = raw[:500] or f"{req.topic} is a foundational building block in {req.skill}."
        analogy = "Think of it like learning a recipe: understand the main spice first, then improvise!"
        example = f"Try applying {req.topic} to one small everyday example today."
        drill = f"In your own words, how would you explain {req.topic} to a friend?"
        lesson = {
            "hook": hook,
            "explanation": explanation,
            "analogy": analogy,
            "example": example,
            "drill_question": drill,
            "key_terms": terms,
            "slides": _build_default_slides(req.topic, hook, explanation, analogy, example, drill, terms),
        }
    else:
        raw_terms = data.get("key_terms") if isinstance(data.get("key_terms"), list) else []
        terms = [
            {"term": str(i.get("term")).strip(), "meaning": str(i.get("meaning") or "").strip()}
            for i in raw_terms[:5]
            if isinstance(i, dict) and i.get("term")
        ] or [{"term": req.topic, "meaning": f"Key idea from {req.skill}"}]
        hook = str(data.get("hook") or f"Ready to master {req.topic}?").strip()
        explanation = str(data.get("explanation") or "").strip()
        analogy = str(data.get("analogy") or "").strip()
        example = str(data.get("example") or "").strip()
        drill = str(data.get("drill_question") or f"Summarize {req.topic} in one sentence.").strip()

        raw_slides = data.get("slides") if isinstance(data.get("slides"), list) else []
        slides: List[Dict[str, Any]] = []
        for idx, s in enumerate(raw_slides[:8], start=1):
            if not isinstance(s, dict):
                continue
            slides.append({
                "type": str(s.get("type") or "concept").strip(),
                "badge": str(s.get("badge") or f"Slide {idx}").strip(),
                "title": str(s.get("title") or req.topic).strip(),
                "body": str(s.get("body") or "").strip(),
                "highlight": str(s.get("highlight") or "").strip(),
                "check_question": str(s.get("check_question") or "").strip(),
                "check_answer": str(s.get("check_answer") or "").strip(),
            })
        if len(slides) < 4:
            slides = _build_default_slides(req.topic, hook, explanation, analogy, example, drill, terms)

        lesson = {
            "hook": hook,
            "explanation": explanation,
            "analogy": analogy,
            "example": example,
            "drill_question": drill,
            "key_terms": terms,
            "slides": slides,
        }

    if req.node_id:
        db.save_node_lesson(req.node_id, lesson)

    return {"skill": req.skill, "topic": req.topic, "node_id": req.node_id, **lesson}


# ---------------------------------------------------------------------------
# Persistent Socratic Tutor (SQLite + FTS5 RAG Context)
# ---------------------------------------------------------------------------

@app.post("/api/tutor")
def socratic_tutor(req: TutorRequest) -> Dict[str, Any]:
    lang = _normalize_lang(req.native_language, "hi-IN")
    client = _get_client()

    # Ground Socratic tutor in FTS5 context from the learner's own academy notes/lessons/vocab!
    hits = db.search_academy(req.user_message, limit=4)
    context_lines = [f"- [{h['entity_type']}] {h['title']}: {h['content'][:160]}" for h in hits]
    fts_context = "\n".join(context_lines) if context_lines else "None yet."

    system_prompt = (
        f"You are GuruMantra, a friendly Socratic micro-tutor helping a learner master '{req.skill}'. "
        f"Preferred support language: {_lang_name(lang)} ({lang}).\n"
        f"Relevant learner context from their SQLite academy:\n{fts_context}\n\n"
        "SOCRATIC RULES:\n"
        "1. Praise any right instinct first.\n"
        "2. Never dump the complete final answer immediately — give ONE small digestible hint or analogy.\n"
        "3. End with ONE gentle guiding question.\n"
        "4. Keep replies crisp (2–4 short sentences), warm, and encouraging.\n"
        'Return ONLY valid JSON: {"reply": "...", "hint_chips": ["chip 1", "chip 2", "chip 3"]}.'
    )

    messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
    history_rows = db.get_tutor_history(req.track_id, limit=10) if req.track_id else [t.model_dump() for t in req.history[-10:]]
    for turn in history_rows[-10:]:
        role = "assistant" if turn.get("role") == "assistant" else "user"
        content = (turn.get("content") or "").strip()
        if content:
            messages.append({"role": role, "content": content})
    user_msg = req.user_message.strip()
    messages.append({"role": "user", "content": user_msg})

    if req.track_id:
        db.add_tutor_message(req.track_id, "user", user_msg, [])

    try:
        response = client.chat.completions(
            model=TUTOR_MODEL,
            messages=messages,
            temperature=0.65,
            max_tokens=550,
            response_format={"type": "json_object"},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Sarvam 105B tutor request failed: {_safe_error(exc)}") from exc

    raw = _extract_text_content(response)
    parsed = _extract_json(raw)
    if parsed and parsed.get("reply"):
        reply_text = str(parsed["reply"]).strip()
        chips_raw = parsed.get("hint_chips")
        hint_chips = [str(c).strip() for c in chips_raw[:3] if str(c).strip()] if isinstance(chips_raw, list) else []
    else:
        reply_text = raw
        hint_chips = []
    hint_chips = hint_chips or ["Give me a tiny hint", "Try a new analogy", "Am I on the right track?"]

    saved_msg = db.add_tutor_message(req.track_id, "assistant", reply_text, hint_chips) if req.track_id else None
    return {
        "reply": reply_text,
        "hint_chips": hint_chips,
        "context_used": len(hits),
        "message_id": saved_msg["id"] if saved_msg else None,
    }


# ---------------------------------------------------------------------------
# Practice Grader + Sarvam Prism Readiness Engine + Feynman Challenge
# ---------------------------------------------------------------------------

@app.post("/api/grade")
def grade_answer(req: GradeRequest) -> Dict[str, Any]:
    system_prompt = (
        "You are an encouraging mastery coach grading a learner's practice answer. "
        "Return ONLY valid JSON (no markdown fences): "
        "{"
        '"score_0_100": 85, '
        '"xp_earned": 45, '
        '"strengths": "1 specific sentence celebrating what they nailed", '
        '"improvement": "1 kind actionable tip to level up", '
        '"model_answer": "a crisp ideal answer in 1-3 sentences"'
        "}."
    )
    user_prompt = f"Skill: {req.skill}\nQuestion: {req.question}\nLearner answer: {req.answer}"
    data, raw = _chat_json(system_prompt, user_prompt, temperature=0.35, max_tokens=600)

    if not data:
        score, xp = 72, 34
        strengths = "Great effort putting your understanding into your own words!"
        improvement = "Add one concrete example next time to sharpen the explanation."
        model_answer = raw[:400] or "A strong answer states the core idea clearly and backs it with an example."
    else:
        try:
            score = max(0, min(100, int(round(float(data.get("score_0_100", 70))))))
        except (TypeError, ValueError):
            score = 70
        xp_default = 15 + int(score * 0.45)
        try:
            xp = max(10, min(80, int(round(float(data.get("xp_earned", xp_default))))))
        except (TypeError, ValueError):
            xp = xp_default
        strengths = str(data.get("strengths") or "Nice attempt engaging directly with the prompt.").strip()
        improvement = str(data.get("improvement") or "Add a quick concrete example for extra clarity.").strip()
        model_answer = str(data.get("model_answer") or "").strip()

    prism, prism_fallback, prism_note = _evaluate_prism_readiness(req.skill, req.question, req.answer, fallback_score=score)

    unlocked_node_id = None
    if req.track_id:
        db.record_practice_attempt(
            req.track_id, req.node_id, "text", req.question, req.answer, score, xp,
            {"strengths": strengths, "improvement": improvement, "model_answer": model_answer, "prism": prism},
        )
        if score >= 50 and req.node_id:
            comp = db.complete_lesson_node(req.track_id, req.node_id, bonus_xp=20)
            unlocked_node_id = comp.get("unlocked_node_id")

    return {
        "score_0_100": score,
        "xp_earned": xp,
        "strengths": strengths,
        "improvement": improvement,
        "model_answer": model_answer,
        "prism": prism,
        "prism_fallback": prism_fallback,
        "prism_note": prism_note,
        "unlocked_node_id": unlocked_node_id,
    }


@app.post("/api/feynman")
def feynman_challenge(req: FeynmanRequest) -> Dict[str, Any]:
    t_primary = db.get_track_detail(req.track_id)
    t_other = db.get_track_detail(req.other_track_id)
    if not t_primary or not t_other:
        raise HTTPException(status_code=404, detail="One or both skill tracks were not found.")

    system_prompt = (
        "You are an imaginative Cross-Skill Feynman Examiner. The learner explained a concept from Skill A "
        "by connecting or translating it into the mental model of Skill B. "
        "Return ONLY valid JSON (no markdown fences): "
        "{"
        '"score_0_100": 84, '
        '"xp_earned": 55, '
        '"bridge_title": "Catchy 4-6 word bridge title", '
        '"strengths": "What made the analogy or explanation click", '
        '"gap": "One subtle nuance or edge case to tighten", '
        '"refined_bridge": "A vivid 2-sentence cross-skill explanation linking both skills"'
        "}."
    )
    user_prompt = (
        f"Primary Skill (A): {t_primary['name']}\n"
        f"Bridge Skill (B): {t_other['name']}\n"
        f"Concept being taught: {req.concept}\n"
        f"Learner's Feynman explanation: {req.explanation}"
    )
    data, raw = _chat_json(system_prompt, user_prompt, temperature=0.45, max_tokens=750)
    score = max(0, min(100, int((data or {}).get("score_0_100", 78))))
    xp = max(20, min(90, int((data or {}).get("xp_earned", 25 + score * 0.45))))
    bridge_title = str((data or {}).get("bridge_title") or f"{t_primary['name']} × {t_other['name']}").strip()
    strengths = str((data or {}).get("strengths") or "Creative mental model linking two very different domains!").strip()
    gap = str((data or {}).get("gap") or "Clarify where the analogy stops holding true.").strip()
    refined = str((data or {}).get("refined_bridge") or raw[:360]).strip()

    prism, prism_fallback, prism_note = _evaluate_prism_readiness(
        f"{t_primary['name']} × {t_other['name']}",
        f"Explain '{req.concept}' using {t_other['name']}",
        req.explanation,
        fallback_score=score,
    )

    db.record_practice_attempt(
        req.track_id, None, "feynman",
        f"Cross-Skill Feynman: {req.concept} via {t_other['name']}",
        req.explanation, score, xp,
        {"bridge_title": bridge_title, "strengths": strengths, "gap": gap, "refined_bridge": refined, "prism": prism},
    )

    return {
        "score_0_100": score,
        "xp_earned": xp,
        "bridge_title": bridge_title,
        "strengths": strengths,
        "gap": gap,
        "refined_bridge": refined,
        "primary_track": t_primary["name"],
        "other_track": t_other["name"],
        "prism": prism,
        "prism_fallback": prism_fallback,
        "prism_note": prism_note,
    }


# ---------------------------------------------------------------------------
# Vocabulary SM-2 Deck CRUD
# ---------------------------------------------------------------------------

@app.get("/api/vocab")
def get_vocab(track_id: Optional[str] = None, due_only: bool = False) -> Dict[str, Any]:
    cards = db.list_vocab(track_id=track_id or None, due_only=due_only)
    return {"cards": cards, "total": len(cards), "due_count": sum(1 for c in cards if c["is_due"])}


@app.post("/api/vocab")
def create_vocab(req: VocabCreateRequest) -> Dict[str, Any]:
    native_script = req.native_script.strip()
    translit = req.transliteration.strip()
    if req.auto_localize and (not native_script or not translit):
        try:
            loc = localize_text(LocalizeRequest(text=req.term, target_language_code=req.target_language_code))
            native_script = native_script or loc.get("translated_text", "")
            translit = translit or loc.get("transliterated_text", "")
        except HTTPException:
            pass
    card = db.add_vocab_card(
        track_id=req.track_id, term=req.term, meaning=req.meaning,
        transliteration=translit, native_script=native_script, example_usage=req.example_usage,
    )
    if not card:
        raise HTTPException(status_code=404, detail="Track not found.")
    return card


@app.post("/api/vocab/{card_id}/review")
def review_vocab(card_id: str, req: VocabReviewRequest) -> Dict[str, Any]:
    res = db.review_vocab_card(card_id, req.quality)
    if not res:
        raise HTTPException(status_code=404, detail="Vocab card not found.")
    return res


@app.delete("/api/vocab/{card_id}")
def delete_vocab(card_id: str) -> Dict[str, Any]:
    if not db.delete_vocab_card(card_id):
        raise HTTPException(status_code=404, detail="Vocab card not found.")
    return {"deleted": True, "id": card_id}


# ---------------------------------------------------------------------------
# Mayura Translate + Transliterate
# ---------------------------------------------------------------------------

@app.post("/api/localize")
def localize_text(req: LocalizeRequest) -> Dict[str, Any]:
    client = _get_client()
    target = _normalize_lang(req.target_language_code, "hi-IN")
    source = req.source_language_code if req.source_language_code in SUPPORTED_LANGUAGES or req.source_language_code == "auto" else "auto"
    snippet = req.text.strip()[:950]

    warnings: List[str] = []
    translated_text = snippet
    transliterated_text = snippet
    detected_source = source

    if target != "en-IN" or source != "en-IN":
        try:
            tr_resp = client.text.translate(
                input=snippet, source_language_code=source,
                target_language_code=target, model=TRANSLATE_MODEL, mode="modern-colloquial",
            )
            translated_text = getattr(tr_resp, "translated_text", snippet) or snippet
            detected_source = getattr(tr_resp, "source_language_code", source) or source
        except Exception as exc:
            warnings.append(f"Mayura fallback ({_safe_error(exc)})")
            try:
                tr_resp = client.text.translate(
                    input=snippet, source_language_code=source,
                    target_language_code=target, model="sarvam-translate:v1",
                )
                translated_text = getattr(tr_resp, "translated_text", snippet) or snippet
                detected_source = getattr(tr_resp, "source_language_code", source) or source
            except Exception as exc2:
                warnings.append(f"Translation unavailable: {_safe_error(exc2)}")

    try:
        if target != "en-IN":
            tl_resp = client.text.transliterate(
                input=translated_text[:950], source_language_code=target, target_language_code="en-IN",
            )
            transliterated_text = getattr(tl_resp, "transliterated_text", translated_text) or translated_text
        else:
            tl_resp = client.text.transliterate(
                input=snippet, source_language_code="auto", target_language_code="en-IN",
            )
            transliterated_text = getattr(tl_resp, "transliterated_text", snippet) or snippet
    except Exception as exc:
        warnings.append(f"Transliteration note: {_safe_error(exc)}")
        transliterated_text = translated_text

    return {
        "original_text": snippet,
        "translated_text": translated_text,
        "transliterated_text": transliterated_text,
        "source_language_code": detected_source,
        "target_language_code": target,
        "target_language_name": _lang_name(target),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Bulbul TTS (SQLite Audio-Cached) & Saaras STT Voice Check (+ Prism)
# ---------------------------------------------------------------------------

@app.post("/api/speak")
def speak_text(req: SpeakRequest) -> Dict[str, Any]:
    return _synthesize_cached_tts(req.text, req.language_code, req.speaker, req.pace)


@app.post("/api/speak-check")
async def speak_check(
    file: UploadFile = File(...),
    expected_text: str = Form(""),
    language_code: str = Form("en-IN"),
    track_id: str = Form(""),
    node_id: str = Form(""),
) -> Dict[str, Any]:
    client = _get_client()
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

    lang = language_code if language_code in SUPPORTED_LANGUAGES else "unknown"
    filename = file.filename or "recording.webm"
    content_type = file.content_type or "audio/webm"
    codec = _detect_audio_codec(filename, content_type)

    stt_kwargs: Dict[str, Any] = {
        "file": (filename, audio_bytes, content_type),
        "model": STT_MODEL,
        "mode": "transcribe",
        "language_code": lang,
    }
    if codec:
        stt_kwargs["input_audio_codec"] = codec
    keyterms = _tokenize_for_match(expected_text)[:12]
    if keyterms:
        stt_kwargs["keyterms"] = keyterms

    try:
        stt_resp = client.speech_to_text.transcribe(**stt_kwargs)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Saaras STT failed: {_safe_error(exc)}") from exc

    transcript = (getattr(stt_resp, "transcript", "") or "").strip()
    detected_lang = getattr(stt_resp, "language_code", lang) or lang

    match = _compute_phrase_match(expected_text, transcript) if expected_text.strip() else {
        "match_score": 85 if transcript else 0,
        "matched_words": _tokenize_for_match(transcript),
        "missing_words": [],
        "extra_words": [],
    }

    feedback_text = ""
    xp_earned = max(10, min(65, 15 + int(match["match_score"] * 0.42)))
    if expected_text.strip() and transcript:
        try:
            data, raw = _chat_json(
                "You are a warm pronunciation coach. Compare the expected phrase and transcript. "
                'Return ONLY valid JSON: {"feedback": "1-2 upbeat coaching sentences", "tip": "1 quick rhythm/mouth tip"}.',
                f"Expected: {expected_text}\nHeard: {transcript}\nLang: {detected_lang}\nScore: {match['match_score']}/100",
                temperature=0.4, max_tokens=220,
            )
            if data and data.get("feedback"):
                feedback_text = str(data["feedback"]).strip()
                if data.get("tip"):
                    feedback_text = f"{feedback_text} Tip: {str(data['tip']).strip()}"
            elif raw:
                feedback_text = raw[:260]
        except HTTPException:
            feedback_text = ""

    if not feedback_text:
        if not transcript:
            feedback_text = "We didn't catch speech clearly — try speaking a little closer to the mic at a steady pace!"
        elif match["match_score"] >= 85:
            feedback_text = "Spot-on pronunciation! Your rhythm and clarity came through wonderfully."
        elif match["match_score"] >= 55:
            feedback_text = "Awesome effort! Most words landed cleanly — slow down slightly on the missed words."
        else:
            feedback_text = "Great first try! Play the Bulbul audio once, then repeat phrase-by-phrase."

    prism, prism_fallback, prism_note = _evaluate_prism_readiness(
        f"Speaking ({detected_lang})",
        f"Pronounce aloud: {expected_text or 'open phrase'}",
        transcript or "[silence]",
        fallback_score=match["match_score"],
    )

    if track_id.strip():
        db.record_practice_attempt(
            track_id.strip(), node_id.strip() or None, "voice",
            f"Say aloud: {expected_text or 'Free speaking drill'}",
            transcript or "(no speech detected)",
            match["match_score"], xp_earned,
            {
                "feedback": feedback_text,
                "matched_words": match["matched_words"],
                "missing_words": match["missing_words"],
                "prism": prism,
            },
        )

    return {
        "transcript": transcript,
        "expected_text": expected_text,
        "detected_language": detected_lang,
        "match_score": match["match_score"],
        "matched_words": match["matched_words"],
        "missing_words": match["missing_words"],
        "extra_words": match["extra_words"],
        "feedback": feedback_text,
        "xp_earned": xp_earned,
        "prism": prism,
        "prism_fallback": prism_fallback,
        "prism_note": prism_note,
        "model": STT_MODEL,
    }


# ---------------------------------------------------------------------------
# Exports (.md Handbook & Anki CSV)
# ---------------------------------------------------------------------------

@app.get("/api/export/markdown/{track_id}")
def export_markdown(track_id: str) -> PlainTextResponse:
    md = db.export_track_markdown(track_id)
    if md is None:
        raise HTTPException(status_code=404, detail="Track not found.")
    return PlainTextResponse(
        content=md,
        headers={"Content-Disposition": f'attachment; filename="{track_id}-gurumantra-handbook.md"'},
    )


@app.get("/api/export/anki/{track_id}")
def export_anki(track_id: str) -> PlainTextResponse:
    csv_text = db.export_track_anki_csv(track_id)
    if csv_text is None:
        raise HTTPException(status_code=404, detail="Track not found.")
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{track_id}-anki-vocab.csv"'},
    )


# ---------------------------------------------------------------------------
# Static Files (served at BOTH / and /static)
# ---------------------------------------------------------------------------

@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
from invention import router as invention_router
app.include_router(invention_router)

if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="root_static")


if __name__ == "__main__":
    uvicorn.run("app:app", host="127.0.0.1", port=8004, reload=False)

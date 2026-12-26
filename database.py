"""SQLite WAL persistence layer + FTS5 search + SM-2 + audio cache for GuruMantra Studio v2."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

DB_PATH = Path(__file__).resolve().parent / "gurumantra.db"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def audio_cache_key(language_code: str, speaker: str, text: str) -> str:
    payload = f"{language_code.strip()}|{speaker.strip().lower()}|{text.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _safe_json_loads(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return fallback


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS skill_tracks (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                level TEXT DEFAULT 'Beginner',
                native_language TEXT DEFAULT 'hi-IN',
                icon TEXT DEFAULT '✨',
                color TEXT DEFAULT '#4F46E5',
                description TEXT DEFAULT '',
                xp INTEGER DEFAULT 0,
                total_nodes INTEGER DEFAULT 5,
                completed_nodes INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS lesson_nodes (
                id TEXT PRIMARY KEY,
                track_id TEXT NOT NULL,
                order_num INTEGER NOT NULL,
                title TEXT NOT NULL,
                minutes INTEGER DEFAULT 5,
                goal TEXT DEFAULT '',
                key_phrase TEXT DEFAULT '',
                status TEXT DEFAULT 'active',
                lesson_json TEXT DEFAULT '{}',
                completed_at TEXT,
                FOREIGN KEY (track_id) REFERENCES skill_tracks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS vocabulary_cards (
                id TEXT PRIMARY KEY,
                track_id TEXT NOT NULL,
                term TEXT NOT NULL,
                meaning TEXT NOT NULL,
                transliteration TEXT DEFAULT '',
                native_script TEXT DEFAULT '',
                example_usage TEXT DEFAULT '',
                ease REAL DEFAULT 2.5,
                interval_days INTEGER DEFAULT 0,
                repetitions INTEGER DEFAULT 0,
                lapses INTEGER DEFAULT 0,
                due_at TEXT NOT NULL,
                last_reviewed_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (track_id) REFERENCES skill_tracks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tutor_messages (
                id TEXT PRIMARY KEY,
                track_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                hint_chips_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY (track_id) REFERENCES skill_tracks(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS practice_attempts (
                id TEXT PRIMARY KEY,
                track_id TEXT NOT NULL,
                node_id TEXT,
                mode TEXT DEFAULT 'text',
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                score INTEGER DEFAULT 0,
                xp_earned INTEGER DEFAULT 0,
                feedback_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY (track_id) REFERENCES skill_tracks(id) ON DELETE CASCADE,
                FOREIGN KEY (node_id) REFERENCES lesson_nodes(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS study_logs (
                id TEXT PRIMARY KEY,
                track_id TEXT,
                minutes INTEGER DEFAULT 5,
                xp INTEGER DEFAULT 0,
                study_date TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (track_id) REFERENCES skill_tracks(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS audio_cache (
                id TEXT PRIMARY KEY,
                cache_key TEXT UNIQUE NOT NULL,
                language_code TEXT NOT NULL,
                speaker TEXT NOT NULL,
                audio_base64 TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_nodes_track ON lesson_nodes(track_id, order_num);
            CREATE INDEX IF NOT EXISTS idx_vocab_track ON vocabulary_cards(track_id);
            CREATE INDEX IF NOT EXISTS idx_vocab_due ON vocabulary_cards(due_at);
            CREATE INDEX IF NOT EXISTS idx_tutor_track ON tutor_messages(track_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_attempts_track ON practice_attempts(track_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_study_date ON study_logs(study_date);
            """
        )

        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS academy_fts USING fts5(
                entity_type,
                entity_id UNINDEXED,
                track_id UNINDEXED,
                track_name,
                title,
                content
            );
            """
        )

        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('daily_xp_goal', '120')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('preferred_language', 'hi-IN')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('preferred_speaker', 'priya')")

        conn.execute("UPDATE lesson_nodes SET status = 'active' WHERE status = 'locked'")
        for sid, mono in (("track_hindi", "HI"), ("track_python", "PY"), ("track_sysdesign", "SD"), ("track_finance", "FN"), ("track_tamil", "TA"), ("track_ai", "AI")):
            conn.execute("UPDATE skill_tracks SET icon = ? WHERE id = ?", (mono, sid))
        count = conn.execute("SELECT COUNT(*) FROM skill_tracks").fetchone()[0]
        if count == 0:
            _seed_academy(conn)
        else:
            # Non-destructive content upgrade: if older seed lacks new tracks or full 7-node lessons, refresh seeded tracks
            has_tamil = conn.execute("SELECT 1 FROM skill_tracks WHERE id = 'track_tamil'").fetchone()
            node4 = conn.execute("SELECT lesson_json FROM lesson_nodes WHERE id = 'node_hindi_4'").fetchone()
            node3 = conn.execute("SELECT lesson_json FROM lesson_nodes WHERE id = 'node_sd_3'").fetchone()
            needs_upgrade = (not has_tamil) or (node4 and (not node4["lesson_json"] or node4["lesson_json"].strip() == "{}")) or (node3 and (not node3["lesson_json"] or node3["lesson_json"].strip() == "{}"))
            if needs_upgrade:
                seeded_ids = ("track_hindi", "track_python", "track_sysdesign", "track_finance", "track_tamil", "track_ai")
                for sid in seeded_ids:
                    conn.execute("DELETE FROM skill_tracks WHERE id = ?", (sid,))
                    conn.execute("DELETE FROM academy_fts WHERE track_id = ?", (sid,))
                conn.execute("DELETE FROM study_logs WHERE note = 'Seeded micro-study session'")
                _seed_academy(conn)


def _index_fts(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: str,
    track_id: str,
    track_name: str,
    title: str,
    content: str,
) -> None:
    conn.execute(
        "DELETE FROM academy_fts WHERE entity_type = ? AND entity_id = ?",
        (entity_type, entity_id),
    )
    conn.execute(
        """
        INSERT INTO academy_fts (entity_type, entity_id, track_id, track_name, title, content)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (entity_type, entity_id, track_id, track_name, title, content),
    )


def _delete_fts(conn: sqlite3.Connection, entity_type: str, entity_id: str) -> None:
    conn.execute(
        "DELETE FROM academy_fts WHERE entity_type = ? AND entity_id = ?",
        (entity_type, entity_id),
    )


def _recalc_track_counts(conn: sqlite3.Connection, track_id: str) -> None:
    row = conn.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS done
        FROM lesson_nodes WHERE track_id = ?
        """,
        (track_id,),
    ).fetchone()
    total = int(row["total"] or 0)
    done = int(row["done"] or 0)
    conn.execute(
        "UPDATE skill_tracks SET total_nodes = ?, completed_nodes = ?, updated_at = ? WHERE id = ?",
        (total, done, utc_now_iso(), track_id),
    )


def _seed_academy(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    today = datetime.now().date()

    tracks_data: List[Dict[str, Any]] = [
        {
            "id": "track_hindi",
            "name": "Spoken Hindi",
            "level": "Beginner",
            "native_language": "hi-IN",
            "icon": "HI",
            "color": "#EC4899",
            "description": "Speak warm, natural everyday Hindi — from chai-stall greetings to confident street directions.",
            "xp": 340,
            "nodes": [
                {
                    "id": "node_hindi_1",
                    "title": "Warm Greetings & Chai Talk",
                    "minutes": 4,
                    "goal": "Greet friends, elders, and shopkeepers naturally with polite tone markers.",
                    "key_phrase": "नमस्ते, आप कैसे हैं?",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=5)).isoformat() + "T09:15:00+00:00",
                    "lesson": {
                        "hook": "One polite word — 'जी' (ji) — instantly upgrades any Hindi sentence from casual to warm and respectful!",
                        "explanation": "Hindi distinguishes between respectful address ('आप' / aap) and friendly peer speech ('तुम' / tum). When meeting someone new or greeting elders, always pair 'नमस्ते' (namaste) with 'आप कैसे हैं?' (aap kaise hain — how are you?). In quick chats, adding 'जी' shows instant kindness and cultural fluency.",
                        "analogy": "Think of 'आप' and 'जी' like polite seasoning in chai — just a tiny pinch turns plain water into something welcoming.",
                        "example": "A: नमस्ते जी! आप कैसे हैं? (Namaste ji! Aap kaise hain?)\nB: मैं ठीक हूँ, धन्यवाद! और आप? (Main theek hoon, dhanyavaad! Aur aap?)\nA: बहुत बढ़िया! एक चाय मिलेगी? (Bahut badhiya! Ek chai milegi?)",
                        "drill_question": "How would you politely greet an older neighbor and ask how they are doing in Hindi?",
                        "key_terms": [
                            {"term": "नमस्ते जी", "meaning": "Respectful hello (namaste ji)"},
                            {"term": "आप कैसे हैं?", "meaning": "How are you? — polite (aap kaise hain?)"},
                            {"term": "मैं ठीक हूँ", "meaning": "I am fine (main theek hoon)"},
                            {"term": "धन्यवाद", "meaning": "Thank you (dhanyavaad)"},
                        ],
                    },
                },
                {
                    "id": "node_hindi_2",
                    "title": "Numbers & Market Bargaining",
                    "minutes": 5,
                    "goal": "Ask prices, understand common numbers, and negotiate playfully at a bazaar.",
                    "key_phrase": "यह कितने का है?",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=3)).isoformat() + "T18:20:00+00:00",
                    "lesson": {
                        "hook": "You only need three phrases to shop like a local at any Indian street market.",
                        "explanation": "Start with 'यह कितने का है?' (yeh kitne ka hai — how much is this?). To respond gently if the price feels high, smile and say 'थोड़ा कम कीजिए' (thoda kam kijiye — please reduce it a little). End every exchange with a cheerful 'भैया, ठीक है!' (bhaiya, theek hai — alright, brother!).",
                        "analogy": "Market bargaining in Hindi is less like a debate and more like a friendly volleyball rally — always keep a smile on the return shot.",
                        "example": "Customer: भैया, यह आम कितने के हैं? (Bhaiya, yeh aam kitne ke hain?)\nVendor: सौ रुपये किलो। (Sau rupaye kilo.)\nCustomer: थोड़ा कम कीजिए, अस्सी में दे दीजिए! (Thoda kam kijiye, assi mein de dijiye!)",
                        "drill_question": "Write a two-line mini dialogue asking the price of a scarf and politely asking for a small discount.",
                        "key_terms": [
                            {"term": "कितने का है", "meaning": "How much is it? (kitne ka hai)"},
                            {"term": "थोड़ा कम कीजिए", "meaning": "Please lower it a bit (thoda kam kijiye)"},
                            {"term": "सौ रुपये", "meaning": "One hundred rupees (sau rupaye)"},
                        ],
                    },
                },
                {
                    "id": "node_hindi_3",
                    "title": "Ordering Street Food Like a Pro",
                    "minutes": 5,
                    "goal": "Customize spice levels, ask for extras, and compliment the food warmly.",
                    "key_phrase": "थोड़ा कम तीखा बनाइए",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Want crispy chaat without burning your tongue? One magic phrase saves every meal.",
                        "explanation": "Use 'कम तीखा' (kam teekha) for mild spice and 'ज़्यादा मीठी चटनी' (zyada meethi chutney) for extra sweet chutney. When asking politely at a counter, verbs often end in '-इए' (-iye): 'बनाइए' (make), 'दीजिए' (give). To delight the chef, finish with 'बहुत स्वादिष्ट था!' (bahut swadisht tha — it was delicious!).",
                        "analogy": "Think of '-इए' at the end of a Hindi verb like the magic word 'please' glued directly onto the action!",
                        "example": "मुझे एक प्लेट पानी पूरी दीजिए — थोड़ा कम तीखा और ज़्यादा मीठी चटनी!\n(Mujhe ek plate paani puri dijiye — thoda kam teekha aur zyada meethi chutney!)",
                        "drill_question": "How do you ask for less spicy food politely using the '-इए' ending?",
                        "key_terms": [
                            {"term": "कम तीखा", "meaning": "Less spicy (kam teekha)"},
                            {"term": "दीजिए", "meaning": "Please give (dijiye)"},
                            {"term": "बहुत स्वादिष्ट", "meaning": "Very delicious (bahut swadisht)"},
                        ],
                    },
                },
                {
                    "id": "node_hindi_4",
                    "title": "Autos, Metros & Directions",
                    "minutes": 6,
                    "goal": "Guide an auto driver smoothly using left, right, straight, and stop cues.",
                    "key_phrase": "आगे से बाएँ मुड़िए",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Three directional words — बाएँ (left), दाएँ (right), और सीधे (straight) — turn any cab or auto ride into a stress-free chat.",
                        "explanation": "In Hindi, 'आगे से' means 'from ahead / up ahead', 'बाएँ मुड़िए' means 'please turn left', and 'दाएँ मुड़िए' means 'please turn right'. To keep going straight, say 'सीधे चलिए' (seedhe chaliye). When you reach your stop, a cheerful 'भैया, यहीं रोक दीजिए!' (bhaiya, yaheen rok dijiye!) works everywhere.",
                        "analogy": "Think of yourself as a friendly human GPS using just 4 buttons: Straight (सीधे), Left (बाएँ), Right (दाएँ), Stop (रोकिए).",
                        "example": "You: भैया, मेट्रो स्टेशन चलेंगे? (Bhaiya, metro station chalenge?)\nDriver: हाँ जी, बैठिए। (Haan ji, baithiye.)\nYou: आगे से बाएँ मुड़िए, फिर सीधे चलिए। यहीं रोक दीजिए! (Aage se baayein mudiye, phir seedhe chaliye. Yaheen rok dijiye!)",
                        "drill_question": "How would you tell an auto driver: 'Go straight, then turn right ahead, and stop right here'?",
                        "key_terms": [
                            {"term": "बाएँ मुड़िए", "meaning": "Please turn left (baayein mudiye)"},
                            {"term": "दाएँ मुड़िए", "meaning": "Please turn right (daayein mudiye)"},
                            {"term": "सीधे चलिए", "meaning": "Please go straight (seedhe chaliye)"},
                            {"term": "यहीं रोक दीजिए", "meaning": "Please stop right here (yaheen rok dijiye)"},
                        ],
                    },
                },
                {
                    "id": "node_hindi_5",
                    "title": "Small Talk & Weekend Plans",
                    "minutes": 6,
                    "goal": "Talk about hobbies, weather, and invite a friend out for evening coffee.",
                    "key_phrase": "चलो शाम को मिलते हैं",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Starting a plan with 'चलो' (chalo — let's) is the warmest way to invite a friend in Hindi.",
                        "explanation": "To ask what someone likes or does on weekends, use 'वीकेंड पर क्या प्लान है?' (weekend par kya plan hai?). Share your own plan with 'मुझे ... पसंद है' (mujhe ... pasand hai — I like ...). Use 'शाम को' (in the evening) or 'कल सुबह' (tomorrow morning) to lock in a time naturally.",
                        "analogy": "'चलो' is like opening a door with a smile — it makes any suggestion feel collaborative instead of formal.",
                        "example": "A: अरे यार, इस वीकेंड पर क्या प्लान है? (Are yaar, is weekend par kya plan hai?)\nB: कुछ खास नहीं! चलो शाम को कॉफ़ी के लिए मिलते हैं। (Kuch khaas nahin! Chalo shaam ko coffee ke liye milte hain.)",
                        "drill_question": "Write a friendly 2-line Hindi invite asking a friend to meet for evening chai.",
                        "key_terms": [
                            {"term": "चलो मिलते हैं", "meaning": "Let's meet up (chalo milte hain)"},
                            {"term": "शाम को", "meaning": "In the evening (shaam ko)"},
                            {"term": "मुझे पसंद है", "meaning": "I like it (mujhe pasand hai)"},
                        ],
                    },
                },
                {
                    "id": "node_hindi_6",
                    "title": "Asking for Help & Emergencies",
                    "minutes": 5,
                    "goal": "Ask for a pharmacy, charger, or Wi-Fi password calmly and politely.",
                    "key_phrase": "क्या आप मेरी मदद कर सकते हैं?",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Pair 'क्या आप...' (can you...) with 'कर सकते हैं?' at the end, and you can ask for help in any situation.",
                        "explanation": "Polite requests in Hindi follow a clean sandwich: 'माफ़ कीजिए' (excuse me) + 'क्या आप मेरी मदद कर सकते हैं?' (can you help me?). If you need a specific place, ask 'पास में दवाई की दुकान कहाँ है?' (where is a pharmacy nearby?). People respond warmly when you lead with 'माफ़ कीजिए'.",
                        "analogy": "'माफ़ कीजिए' is your polite knock on the door before asking any favor.",
                        "example": "माफ़ कीजिए, क्या आप बता सकते हैं कि पास में एटीएम कहाँ है?\n(Maaf kijiye, kya aap bata sakte hain ki paas mein ATM kahaan hai?)",
                        "drill_question": "How do you say 'Excuse me, can you help me?' politely in Hindi?",
                        "key_terms": [
                            {"term": "माफ़ कीजिए", "meaning": "Excuse me / sorry (maaf kijiye)"},
                            {"term": "मदद", "meaning": "Help (madad)"},
                            {"term": "कहाँ है?", "meaning": "Where is it? (kahaan hai?)"},
                        ],
                    },
                },
                {
                    "id": "node_hindi_7",
                    "title": "Storytelling in Past Tense",
                    "minutes": 7,
                    "goal": "Share what you did yesterday using simple past tense markers.",
                    "key_phrase": "कल मैंने एक नई फिल्म देखी",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Once you know 'कल' (yesterday) and 'मैंने' (I did), you can tell real stories about your day!",
                        "explanation": "In Hindi, 'कल' means both yesterday and tomorrow — the verb tells you which! For completed actions with an object, use 'मैंने' (main-ne) + object + past verb like 'देखी' (watched/saw), 'खाया' (ate), or 'किया' (did). Keep your stories punchy with 'फिर' (then) to connect events.",
                        "analogy": "'मैंने' acts like a spotlight saying 'I was the one who did this action!'",
                        "example": "कल मैंने दोस्तों के साथ मसाला डोसा खाया, फिर हमने एक बढ़िया फिल्म देखी।\n(Kal maine doston ke saath masala dosa khaaya, phir humne ek badhiya film dekhi.)",
                        "drill_question": "Tell one sentence in Hindi about something you ate or watched yesterday.",
                        "key_terms": [
                            {"term": "कल", "meaning": "Yesterday / tomorrow (kal)"},
                            {"term": "मैंने खाया", "meaning": "I ate (maine khaaya)"},
                            {"term": "फिर", "meaning": "Then / afterwards (phir)"},
                        ],
                    },
                },
            ],
            "vocab": [
                ("नमस्ते जी", "Polite hello / greetings", "namaste ji", "नमस्ते जी", "नमस्ते जी, अंदर आइए!", 2.5, 4, 2, -1),
                ("आप कैसे हैं?", "How are you? (formal)", "aap kaise hain?", "आप कैसे हैं?", "नमस्ते अंकल, आप कैसे हैं?", 2.6, 5, 2, 0),
                ("यह कितने का है?", "How much does this cost?", "yeh kitne ka hai?", "यह कितने का है?", "भैया, यह किताब कितने की है?", 2.5, 2, 1, 0),
                ("थोड़ा कम कीजिए", "Please lower the price a bit", "thoda kam kijiye", "थोड़ा कम कीजिए", "अच्छा जी, थोड़ा कम कीजिए।", 2.4, 1, 1, 0),
                ("कम तीखा", "Less spicy", "kam teekha", "कम तीखा", "मेरे लिए कम तीखा बनाना।", 2.5, 0, 0, 0),
                ("धन्यवाद", "Thank you very much", "dhanyavaad", "धन्यवाद", "मदद के लिए धन्यवाद!", 2.7, 7, 3, 2),
                ("बाएँ मुड़िए", "Please turn left", "baayein mudiye", "बाएँ मुड़िए", "आगे से बाएँ मुड़िए।", 2.5, 0, 0, 0),
                ("माफ़ कीजिए", "Excuse me / pardon me", "maaf kijiye", "माफ़ कीजिए", "माफ़ कीजिए, रास्ता बताइए।", 2.5, 0, 0, 0),
            ],
            "tutor": [
                ("assistant", "नमस्ते! Welcome to Spoken Hindi! Today we're mastering street-food orders. How do you think you'd turn 'देना' (to give) into a polite 'please give'?", ["Give me a tiny hint", "Try a new analogy", "Check my guess"]),
                ("user", "Maybe add 'ji' or change the ending to 'dijiye'?", []),
                ("assistant", "Spot-on instinct! Adding '-इए' turns verbs into a smooth, polite request — so 'दीजिए' (dijiye) is 'please give'. Now, how would you ask for 'one plate of samosa, less spicy'?", ["How do I say 'less spicy'?", "Say it aloud for me", "Check my sentence"]),
            ],
            "attempts": [
                ("node_hindi_1", "text", "Greet an elder neighbor politely in Hindi.", "Namaste ji, aap kaise hain? Main theek hoon.", 92, 56, {
                    "strengths": "Warm, respectful register with both 'ji' and 'aap'.",
                    "improvement": "Try adding 'धन्यवाद' when replying to someone asking about you.",
                    "model_answer": "नमस्ते जी, आप कैसे हैं? मैं बिल्कुल ठीक हूँ, धन्यवाद!",
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.91, "false": 0.09}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.04, "practice_aloud": 0.14, "spaced_cards": 0.12, "advance": 0.70}}, "fluency_tier": {"type": "score", "answer": "strong", "probabilities": {"emerging": 0.03, "developing": 0.09, "strong": 0.56, "fluent": 0.32}}},
                }),
                ("node_hindi_2", "voice", "Say aloud: यह कितने का है?", "यह कितने का है", 88, 46, {
                    "strengths": "Clear vowel rhythm on 'kitne ka hai'.",
                    "improvement": "Keep the rising pitch gently lifted at 'है' so it sounds naturally inquisitive.",
                    "matched_words": ["यह", "कितने", "का", "है"],
                    "missing_words": [],
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.84, "false": 0.16}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.06, "practice_aloud": 0.22, "spaced_cards": 0.14, "advance": 0.58}}, "fluency_tier": {"type": "score", "answer": "strong", "probabilities": {"emerging": 0.04, "developing": 0.14, "strong": 0.58, "fluent": 0.24}}},
                }),
            ],
        },
        {
            "id": "track_python",
            "name": "Python Basics",
            "level": "Beginner",
            "native_language": "hi-IN",
            "icon": "PY",
            "color": "#4F46E5",
            "description": "Learn Python intuition fast — variables, loops, lists, dicts, and clean functions with playful examples.",
            "xp": 295,
            "nodes": [
                {
                    "id": "node_py_1",
                    "title": "Variables & Labeled Jars",
                    "minutes": 4,
                    "goal": "Store text, numbers, and booleans inside clear, readable variable names.",
                    "key_phrase": "Variables store values with meaningful names",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=6)).isoformat() + "T10:00:00+00:00",
                    "lesson": {
                        "hook": "A variable isn't algebra homework — it's just a sticky-note label on a kitchen jar!",
                        "explanation": "In Python, writing `chai_cups = 2` puts the value `2` into memory and sticks the label `chai_cups` on it. You don't have to declare types upfront: Python figures out whether you're storing text (`str`), whole numbers (`int`), decimals (`float`), or switches (`bool`). Good names make your code read like plain English.",
                        "analogy": "Think of a masala dabba: every small tin holds one spice, and labeling each tin saves you from guessing chili vs. paprika.",
                        "example": "city = 'Bengaluru'\ncups = 2\nis_hot = True\nprint(f'Ordering {cups} hot chai in {city}!')",
                        "drill_question": "Why is `monthly_rent = 15000` better than `x = 15000` in a real Python script?",
                        "key_terms": [
                            {"term": "Variable", "meaning": "A named label pointing to a stored value"},
                            {"term": "f-string", "meaning": "Easy way to insert variables directly inside quotes: f'Hi {name}'"},
                            {"term": "Boolean", "meaning": "A True or False logic switch"},
                        ],
                    },
                },
                {
                    "id": "node_py_2",
                    "title": "Lists & Slicing Magic",
                    "minutes": 5,
                    "goal": "Group ordered items, append new ones, and slice exact chunks cleanly.",
                    "key_phrase": "Python counts list positions from zero",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=2)).isoformat() + "T16:40:00+00:00",
                    "lesson": {
                        "hook": "Ever wondered why programmers start counting at 0? Think of building floors above ground!",
                        "explanation": "A Python `list` holds an ordered sequence inside square brackets `[]`. Index `0` grabs the first item, while `-1` cleverly grabs the last item from the back. Slicing like `items[1:3]` stops just before index 3 — start inclusive, stop exclusive.",
                        "analogy": "Like a train with numbered coaches: `train[0]` is the engine right at the front, and `train[-1]` is the guard van at the tail.",
                        "example": "snacks = ['samosa', 'dhokla', 'jalebi', 'vada']\nfirst = snacks[0]      # 'samosa'\nlast = snacks[-1]      # 'vada'\nmiddle = snacks[1:3]   # ['dhokla', 'jalebi']",
                        "drill_question": "Given `langs = ['Hindi', 'Tamil', 'Telugu', 'Bengali']`, what does `langs[-1]` and `langs[0:2]` return?",
                        "key_terms": [
                            {"term": "Zero-indexing", "meaning": "First element sits at index 0, not 1"},
                            {"term": "Negative index", "meaning": "Counts backwards from the end (-1 is last)"},
                            {"term": "Slicing", "meaning": "Extracting a sublist using [start:stop]"},
                        ],
                    },
                },
                {
                    "id": "node_py_3",
                    "title": "Dictionaries & Fast Lookup",
                    "minutes": 6,
                    "goal": "Map keys to values and safely read optional keys with `.get()`.",
                    "key_phrase": "Use dot get to avoid KeyError",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Searching a list feels like flipping pages; a dictionary jumps straight to the answer in O(1) time!",
                        "explanation": "Dictionaries store `key: value` pairs inside curly braces `{}`. Looking up `scores['Riya']` is instant, but crashes with `KeyError` if `'Riya'` isn't present. Calling `scores.get('Riya', 0)` gracefully hands back a default value instead of breaking your program.",
                        "analogy": "It's your phone's Contacts app: you tap 'Maa' (key) and instantly get her number (value) without scrolling every digit.",
                        "example": "menu = {'masala_chai': 20, 'bun_maska': 35}\nprice = menu.get('coffee', 40)  # Safe fallback: 40\nprint(f'Coffee fallback price: Rs {price}')",
                        "drill_question": "When should you use `dict.get(key, default)` instead of `dict[key]`?",
                        "key_terms": [
                            {"term": "Key-value pair", "meaning": "A unique lookup label mapped to its associated data"},
                            {"term": "KeyError", "meaning": "Error raised when accessing a missing dictionary key"},
                            {"term": ".get() method", "meaning": "Safe lookup that returns a fallback if missing"},
                        ],
                    },
                },
                {
                    "id": "node_py_4",
                    "title": "Loops & List Comprehensions",
                    "minutes": 6,
                    "goal": "Automate repetitive transforms with readable `for` loops and concise comprehensions.",
                    "key_phrase": "Repeat cleanly without copy pasting",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Why write 5 lines of `.append()` when Python lets you transform a whole list in one crystal-clear line?",
                        "explanation": "A `for` loop walks through each item in a list, string, or range one by one. When your goal is simply to transform or filter items into a new list, a list comprehension `[expr for x in items if cond]` does the job faster and with less boilerplate. Keep comprehensions to one simple filter; if logic gets nested, use a regular `for` loop for readability.",
                        "analogy": "A `for` loop is like stamping envelopes one by one at a desk; a list comprehension is a conveyor belt that transforms every item in one smooth pass.",
                        "example": "prices = [100, 250, 80, 400]\ndiscounted = [round(p * 0.9) for p in prices if p >= 100]\nprint(discounted)  # [90, 225, 360]",
                        "drill_question": "Write a list comprehension that squares only the even numbers from `nums = [1, 2, 3, 4, 5, 6]`.",
                        "key_terms": [
                            {"term": "for loop", "meaning": "Iterates over every item in a sequence"},
                            {"term": "List Comprehension", "meaning": "Compact `[expr for x in seq]` list builder"},
                            {"term": "enumerate()", "meaning": "Yields both `(index, item)` in a loop"},
                        ],
                    },
                },
                {
                    "id": "node_py_5",
                    "title": "Functions That Return Value",
                    "minutes": 7,
                    "goal": "Package reusable logic with parameters, defaults, and explicit return values.",
                    "key_phrase": "Small functions are easy to test",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Printing inside a function shows text once — `return` hands you a value you can reuse everywhere!",
                        "explanation": "Define functions with `def name(param=default):` and send results back with `return`. Returning values (instead of just calling `print()`) lets other functions, tests, and pipelines compose your work. Use type hints like `def add(a: int, b: int) -> int:` and short docstrings so teammates know what goes in and out.",
                        "analogy": "A function with `print` is a chef shouting the recipe; a function with `return` hands you the plated dish to serve or garnish further.",
                        "example": "def apply_discount(price: float, pct: float = 0.10) -> float:\n    \"\"\"Return price after percentage discount.\"\"\"\n    return round(price * (1 - pct), 2)\n\ntotal = apply_discount(500) + apply_discount(200, 0.20)",
                        "drill_question": "Why is `return` usually better than `print()` inside reusable helper functions?",
                        "key_terms": [
                            {"term": "def", "meaning": "Keyword that defines a Python function"},
                            {"term": "return", "meaning": "Sends a computed value back to the caller"},
                            {"term": "Default Parameter", "meaning": "Fallback argument value if caller omits it"},
                        ],
                    },
                },
                {
                    "id": "node_py_6",
                    "title": "Error Handling & Safe Files",
                    "minutes": 6,
                    "goal": "Catch expected exceptions gracefully with `try/except` and `with open()`.",
                    "key_phrase": "Catch specific errors never bare except",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "One missing file or bad user input shouldn't crash your whole app — `try/except` turns crashes into calm fallbacks.",
                        "explanation": "Wrap risky I/O or parsing in `try:` and catch specific exceptions like `ValueError` or `FileNotFoundError` — never a bare `except:` that hides bugs. Always open files with `with open(path, encoding='utf-8') as f:` so Python closes the file handle automatically even if an error occurs.",
                        "analogy": "`with open()` is like an automatic door closer, and `try/except` is the safety net under a trapeze.",
                        "example": "try:\n    age = int(user_input)\nexcept ValueError:\n    age = 0  # safe fallback",
                        "drill_question": "Why should you catch `ValueError` instead of using a bare `except:`?",
                        "key_terms": [
                            {"term": "try / except", "meaning": "Catches and recovers from runtime errors"},
                            {"term": "with open()", "meaning": "Context manager that auto-closes files"},
                            {"term": "ValueError", "meaning": "Raised when a type is right but value is invalid"},
                        ],
                    },
                },
                {
                    "id": "node_py_7",
                    "title": "Modules, JSON & Mini CLI",
                    "minutes": 8,
                    "goal": "Combine `json`, `pathlib`, and `if __name__ == '__main__':` into a real script.",
                    "key_phrase": "Guard your script entry point",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "With `pathlib` and `json`, 15 lines of standard-library Python can power a real-world utility!",
                        "explanation": "Python's standard library includes `pathlib.Path` for clean cross-platform file paths and `json` for reading/writing structured data. Always put your script runner inside `if __name__ == '__main__':` so importing your functions in tests doesn't accidentally run the CLI.",
                        "analogy": "`if __name__ == '__main__':` is the front door of your house — guests importing a tool don't trigger the whole party.",
                        "example": "from pathlib import Path\nimport json\n\ndata = json.loads(Path('config.json').read_text(encoding='utf-8'))\nprint(data.get('app', 'GuruMantra'))",
                        "drill_question": "What does `if __name__ == '__main__':` protect against when another file imports your module?",
                        "key_terms": [
                            {"term": "pathlib.Path", "meaning": "Modern object-oriented file path API"},
                            {"term": "json.loads()", "meaning": "Parses a JSON string into Python dicts/lists"},
                            {"term": "__name__ == '__main__'", "meaning": "True only when run directly as a script"},
                        ],
                    },
                },
            ],
            "vocab": [
                ("Variable", "A named label attached to a stored value in memory", "vey-ri-uh-bul", "चर / लेबल नाम", "xp = 120", 2.6, 5, 2, 1),
                ("Zero-indexing", "Counting sequence positions starting from 0", "zee-roh in-dek-sing", "शून्य से गिनती", "fruits[0] gives the first fruit", 2.5, 2, 1, 0),
                ("Dictionary", "Fast key-to-value lookup container in Python", "dik-shuh-ner-ee", "शब्दकोश (Key-Value)", "prices.get('chai', 20)", 2.5, 0, 0, 0),
                ("List Comprehension", "One-line expression that builds a transformed list", "list kom-pri-hen-shun", "संक्षिप्त सूची निर्माण", "[x * 2 for x in nums]", 2.4, 0, 0, 0),
                ("f-string", "Formatted string literal embedding expressions inside {}", "ef-string", "फ़ॉर्मेट की गई स्ट्रिंग", "f'Hello {name}!'", 2.6, 3, 1, 0),
                ("Context Manager", "`with` block that guarantees resource cleanup", "kon-tekst ma-ni-jer", "स्वचालित संसाधन प्रबंधन", "with open('notes.txt') as f:", 2.5, 0, 0, 0),
                ("Return Value", "Output sent back from a function via `return`", "ri-turn val-yoo", "फ़ंक्शन का परिणाम", "return round(total, 2)", 2.5, 0, 0, 0),
            ],
            "tutor": [
                ("assistant", "Hey coder! Ready to crack Python dictionaries? Suppose you want to store every student's exam score and find 'Kabir' instantly. Why might a list of numbers fall short?", ["Hint about labels", "Show a tiny analogy", "Compare list vs dict"]),
                ("user", "A list only knows positions like 0 and 1, not student names.", []),
                ("assistant", "Boom — nailed it! When you want meaningful labels like `'Kabir' -> 94`, a dictionary maps names straight to scores. What happens if we ask for a student who missed the test using `scores['Arjun']`?", ["Does it crash?", "How do we make it safe?", "Show .get()"]),
            ],
            "attempts": [
                ("node_py_2", "text", "What does langs[-1] and langs[0:2] return for ['Hindi', 'Tamil', 'Telugu', 'Bengali']?", "langs[-1] gives Bengali and langs[0:2] gives Hindi and Tamil.", 95, 58, {
                    "strengths": "Exact understanding of negative indexing and half-open slice bounds!",
                    "improvement": "Remember to write them as Python strings inside brackets: ['Hindi', 'Tamil'].",
                    "model_answer": "langs[-1] returns 'Bengali', and langs[0:2] returns ['Hindi', 'Tamil'] because stop index 2 is excluded.",
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.94, "false": 0.06}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.02, "practice_aloud": 0.08, "spaced_cards": 0.12, "advance": 0.78}}, "fluency_tier": {"type": "score", "answer": "fluent", "probabilities": {"emerging": 0.02, "developing": 0.06, "strong": 0.34, "fluent": 0.58}}},
                }),
            ],
        },
        {
            "id": "track_sysdesign",
            "name": "System Design",
            "level": "Intermediate",
            "native_language": "hi-IN",
            "icon": "SD",
            "color": "#0D9488",
            "description": "Design resilient apps at scale — caching, load balancing, queues, sharding, and real trade-offs.",
            "xp": 210,
            "nodes": [
                {
                    "id": "node_sd_1",
                    "title": "Caching & Fast Hot Reads",
                    "minutes": 5,
                    "goal": "Speed up repeated database reads with TTL caches and avoid stale surprises.",
                    "key_phrase": "Cache hot reads and expire smartly",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=4)).isoformat() + "T20:10:00+00:00",
                    "lesson": {
                        "hook": "Why query a giant warehouse shelf every second when 80% of requests ask for the exact same bestseller?",
                        "explanation": "A cache keeps frequently requested data in ultra-fast memory (like Redis or an in-memory map). Cache-aside checks the cache first, falls back to the database on a miss, and stores the result with a Time-To-Live (TTL). Choosing the right TTL balances speed against freshness.",
                        "analogy": "A cafe keeps fresh ginger and tea leaves right beside the stove instead of walking to the storeroom for every single cup.",
                        "example": "1. GET /top-songs -> Check Redis\n2. Cache HIT -> return in 2 ms\n3. Cache MISS -> query Postgres (60 ms) -> SET key EX 300 -> return",
                        "drill_question": "What goes wrong if you cache a user's bank balance for 10 minutes without invalidation?",
                        "key_terms": [
                            {"term": "Cache-aside", "meaning": "App checks cache first; loads DB on miss and populates cache"},
                            {"term": "TTL (Time to Live)", "meaning": "Duration before a cached entry automatically expires"},
                            {"term": "Cache invalidation", "meaning": "Removing stale cache entries when underlying data changes"},
                        ],
                    },
                },
                {
                    "id": "node_sd_2",
                    "title": "Load Balancers & Health Checks",
                    "minutes": 6,
                    "goal": "Distribute traffic evenly and isolate crashing servers automatically.",
                    "key_phrase": "Spread traffic across healthy servers",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "One busy ticket counter creates chaos; a smart usher keeps five queues gliding smoothly!",
                        "explanation": "A Load Balancer sits in front of multiple identical app servers, forwarding incoming requests via strategies like Round Robin or Least Connections. Continuous health checks (`/health`) ensure traffic stops hitting a crashed instance instantly.",
                        "analogy": "Think of a metro station gate manager directing commuters to whichever lane is moving fastest and closing broken gates.",
                        "example": "Client -> Load Balancer (TLS termination) -> [App-1 ✓, App-2 ✓, App-3 ✗ skipped]",
                        "drill_question": "Why is 'Least Connections' often better than 'Round Robin' when some requests take much longer than others?",
                        "key_terms": [
                            {"term": "Round Robin", "meaning": "Routes each request to the next server in circular order"},
                            {"term": "Least Connections", "meaning": "Picks whichever server has the fewest active requests"},
                            {"term": "Health Check", "meaning": "Periodic ping verifying a server is alive and ready"},
                        ],
                    },
                },
                {
                    "id": "node_sd_3",
                    "title": "Message Queues & Backpressure",
                    "minutes": 6,
                    "goal": "Decouple slow background work so APIs stay snappy under traffic spikes.",
                    "key_phrase": "Queue slow work asynchronously",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Never make a user wait 8 seconds for an email or video job — drop it on a queue and reply in 20 ms!",
                        "explanation": "Message queues (like RabbitMQ, SQS, or Redis Streams) sit between fast API producers and slower background workers. When traffic spikes, the queue absorbs the burst instead of crashing your database. Bounded queues apply Backpressure — rejecting or slowing new jobs with HTTP 429 when workers saturate.",
                        "analogy": "A café order ticket rail lets the cashier keep taking orders while baristas work steadily through the line.",
                        "example": "POST /export -> enqueue('build_pdf', job_id) -> 202 Accepted\nWorker consumes queue at steady 20 jobs/sec.",
                        "drill_question": "Why should a message queue be bounded instead of growing infinitely?",
                        "key_terms": [
                            {"term": "Message Queue", "meaning": "Buffer decoupling fast API requests from slow workers"},
                            {"term": "Backpressure", "meaning": "Signaling producers to slow down when consumers are full"},
                            {"term": "Dead-Letter Queue", "meaning": "Side queue holding jobs that failed after max retries"},
                        ],
                    },
                },
                {
                    "id": "node_sd_4",
                    "title": "Database Indexing & Read Replicas",
                    "minutes": 7,
                    "goal": "Eliminate full table scans and scale read-heavy workloads cleanly.",
                    "key_phrase": "Index filters to avoid full scans",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Adding one B-Tree index can turn a 4-second table scan into a 3-millisecond lookup!",
                        "explanation": "Without an index, a database reads every row from disk to answer `WHERE email = ?`. A B-Tree index keeps a sorted lookup structure so queries jump straight to matching rows, though each write must also update the index. When read traffic outgrows one primary node, route analytics and read queries to asynchronous Read Replicas.",
                        "analogy": "An index is the alphabetical index at the back of a textbook — instead of reading all 800 pages, you flip straight to page 412.",
                        "example": "CREATE INDEX idx_orders_user_created ON orders(user_id, created_at DESC);\n-- Turns O(N) full scan into O(log N) indexed seek!",
                        "drill_question": "Why shouldn't you put an index on every single column of a write-heavy table?",
                        "key_terms": [
                            {"term": "B-Tree Index", "meaning": "Sorted tree structure speeding up WHERE and ORDER BY"},
                            {"term": "Read Replica", "meaning": "Follower DB copy serving read-only traffic"},
                            {"term": "Replication Lag", "meaning": "Brief delay before primary writes reach replicas"},
                        ],
                    },
                },
                {
                    "id": "node_sd_5",
                    "title": "Rate Limiting & Graceful Degradation",
                    "minutes": 6,
                    "goal": "Protect APIs during bursts using token buckets and sensible fallbacks.",
                    "key_phrase": "Degrade softly instead of crashing",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "During a sudden traffic spike, returning HTTP 429 or a cached fallback keeps your core service alive!",
                        "explanation": "A Token Bucket rate limiter refills tokens at a steady rate and lets bursts pass up to the bucket capacity; excess requests get `429 Too Many Requests` with a `Retry-After` header. Pair rate limiting with Circuit Breakers and Graceful Degradation: if recommendations fail, still render the checkout page!",
                        "analogy": "A rate limiter is a nightclub bouncer with a clicker, and graceful degradation is turning off decorative lights during a power dip so the kitchen keeps cooking.",
                        "example": "if not token_bucket.allow(user_id):\n    return JSONResponse({'error': 'Slow down'}, status_code=429, headers={'Retry-After': '5'})",
                        "drill_question": "How does Graceful Degradation differ from simply crashing with HTTP 500?",
                        "key_terms": [
                            {"term": "Token Bucket", "meaning": "Burst-friendly rate limiting algorithm"},
                            {"term": "HTTP 429", "meaning": "Standard status code for Too Many Requests"},
                            {"term": "Circuit Breaker", "meaning": "Trips open to stop hammering a failing dependency"},
                        ],
                    },
                },
                {
                    "id": "node_sd_6",
                    "title": "CDNs & Edge Caching",
                    "minutes": 5,
                    "goal": "Serve static assets and cacheable API responses milliseconds away from users.",
                    "key_phrase": "Push static bytes to the edge",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Why haul a 2 MB image across continents when an Edge PoP 20 km away can serve it in 12 ms?",
                        "explanation": "A Content Delivery Network (CDN) caches images, JS, CSS, and public JSON at edge servers close to users. Use `Cache-Control: public, max-age=31536000, immutable` with content-hashed filenames (`app.9f2a.js`) so browsers cache forever without serving stale code.",
                        "analogy": "Instead of flying every coffee bean from one farm for each cup, you stock neighborhood cafes with fresh bags.",
                        "example": "Cache-Control: public, max-age=31536000, immutable\nETag: \"v2-9f2a1c\"",
                        "drill_question": "Why do content-hashed filenames (like `app.9f2a.js`) pair so well with `max-age=31536000`?",
                        "key_terms": [
                            {"term": "CDN Edge PoP", "meaning": "Regional server caching assets near users"},
                            {"term": "Cache-Control", "meaning": "HTTP header governing browser & CDN caching"},
                            {"term": "Cache Busting", "meaning": "Changing filename hash when content updates"},
                        ],
                    },
                },
                {
                    "id": "node_sd_7",
                    "title": "Observability: Logs, Metrics, Traces",
                    "minutes": 7,
                    "goal": "Diagnose production bottlenecks fast using structured logs, p95 latency, and trace IDs.",
                    "key_phrase": "Measure p95 latency not just averages",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Averages lie: if 95% of users load in 50 ms and 5% wait 8 seconds, your average looks fine while users rage-quit!",
                        "explanation": "Observability rests on three pillars: structured JSON Logs (what happened), Metrics like p95/p99 latency and error rate (how healthy), and Distributed Traces with a shared `request_id` (where time went across services). Never log secrets or raw PII in structured logs.",
                        "analogy": "Metrics are your car's dashboard gauges, Logs are the black-box flight recorder, and Traces are the GPS route showing which intersection had traffic.",
                        "example": "logger.info('tts_done', extra={'request_id': req_id, 'latency_ms': 142, 'cache_hit': True})",
                        "drill_question": "Why is p95 latency much more informative than mean (average) latency?",
                        "key_terms": [
                            {"term": "p95 Latency", "meaning": "95th percentile response time — catches tail slowness"},
                            {"term": "Trace ID", "meaning": "Correlation ID followed across every microservice"},
                            {"term": "Structured Logging", "meaning": "Machine-parseable JSON logs for fast filtering"},
                        ],
                    },
                },
            ],
            "vocab": [
                ("Cache-aside", "Read cache first, fall back to DB on miss, then backfill", "kash-uh-said", "कैश-असाइड रणनीति", "Check Redis before Postgres", 2.5, 3, 1, -1),
                ("TTL", "Time-To-Live expiry window for cached data", "tee-tee-el", "समय-सीमा (TTL)", "EX 300 keeps keys for 5 min", 2.6, 4, 2, 0),
                ("Load Balancer", "Traffic router spreading requests across healthy nodes", "lohd ba-lan-ser", "लोड बैलेंसर", "Nginx / Envoy health routing", 2.5, 0, 0, 0),
                ("Backpressure", "Mechanism slowing producers when consumers saturate", "bak-presh-er", "बैकप्रेशर नियंत्रण", "Bounded queue + HTTP 429", 2.4, 0, 0, 0),
                ("B-Tree Index", "Sorted DB structure turning full scans into fast seeks", "bee-tree in-deks", "बी-ट्री इंडेक्स", "CREATE INDEX idx_users_email", 2.5, 0, 0, 0),
                ("Circuit Breaker", "Safety switch that fails fast when a downstream service is down", "sur-kit brey-ker", "सर्किट ब्रेकर", "Open circuit -> serve cached fallback", 2.5, 0, 0, 0),
                ("p95 Latency", "Response time faster than 95% of requests", "pee-95 ley-ten-see", "पी95 लेटेंसी", "Alert if p95 > 400ms", 2.5, 0, 0, 0),
            ],
            "tutor": [
                ("assistant", "Welcome architect! Imagine your app gets featured during a cricket final and reads spike 20×. What is the cheapest layer to place in front of Postgres to absorb repeated identical queries?", ["Hint about memory", "What about TTL?", "Compare cache vs replica"]),
            ],
            "attempts": [
                ("node_sd_1", "text", "Why shouldn't bank balances be cached blindly for 10 minutes?", "Users could see stale balances after making a transfer and accidentally double-spend or panic.", 86, 52, {
                    "strengths": "Immediately spotted both UX confusion and financial consistency risk.",
                    "improvement": "Mention either strong consistency reads or write-through invalidation on debit/credit events.",
                    "model_answer": "Stale balances risk user distrust and erroneous transactions. Financial balances need strong consistency or immediate cache invalidation on writes.",
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.87, "false": 0.13}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.05, "practice_aloud": 0.07, "spaced_cards": 0.18, "advance": 0.70}}, "fluency_tier": {"type": "score", "answer": "strong", "probabilities": {"emerging": 0.03, "developing": 0.12, "strong": 0.55, "fluent": 0.30}}},
                }),
            ],
        },
        {
            "id": "track_finance",
            "name": "Personal Finance",
            "level": "Beginner",
            "native_language": "hi-IN",
            "icon": "FN",
            "color": "#F59E0B",
            "description": "Master simple money systems — 50/30/20 budgets, emergency cushions, SIP compounding, and smart risk.",
            "xp": 185,
            "nodes": [
                {
                    "id": "node_fin_1",
                    "title": "The 50 / 30 / 20 Money Map",
                    "minutes": 4,
                    "goal": "Sort every rupee of take-home income into needs, wants, and future-you savings.",
                    "key_phrase": "Pay future you first every month",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=1)).isoformat() + "T08:45:00+00:00",
                    "lesson": {
                        "hook": "Budgets fail when they feel like a prison; the 50/30/20 map works like three friendly buckets!",
                        "explanation": "Divide your monthly take-home pay into 50% Needs (rent, groceries, bills), 30% Wants (eating out, travel, fun), and 20% Savings/Investments (emergency fund, SIPs). Automating the 20% transfer on payday means you never have to rely on willpower on the 28th.",
                        "analogy": "Think of a thali plate with fixed compartments — when each portion has its own bowl, dal never drowns out dessert.",
                        "example": "Take-home ₹60,000:\n• Needs (50%): ₹30,000\n• Wants (30%): ₹18,000\n• Future-You (20%): ₹12,000 auto-transferred on the 1st!",
                        "drill_question": "Why does automating your 20% savings on payday beat saving 'whatever is left' at month-end?",
                        "key_terms": [
                            {"term": "Take-home pay", "meaning": "Net income arriving in your bank after taxes"},
                            {"term": "Pay yourself first", "meaning": "Moving savings automatically before discretionary spending"},
                            {"term": "Needs vs Wants", "meaning": "Essential living costs vs optional lifestyle upgrades"},
                        ],
                    },
                },
                {
                    "id": "node_fin_2",
                    "title": "Emergency Fund Cushion",
                    "minutes": 5,
                    "goal": "Size a liquid 3–6 month safety buffer so surprises never become high-interest debt.",
                    "key_phrase": "Three to six months of essentials",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "An emergency fund doesn't try to make you rich — it keeps one bad week from wrecking three good years.",
                        "explanation": "Multiply your essential monthly expenses (not total income!) by 3 to 6 months. Keep it somewhere safe and liquid — like a high-yield savings account or sweep-in FD — rather than volatile stocks.",
                        "analogy": "It's the spare tire in your car trunk: boring on sunny days, priceless the moment you hit a nail on the highway.",
                        "example": "Essential costs = ₹28,000/month -> Target 6-month buffer = ₹1,68,000 in a liquid account.",
                        "drill_question": "Why shouldn't your emergency fund be invested purely in small-cap equity funds?",
                        "key_terms": [
                            {"term": "Liquidity", "meaning": "How fast you can convert an asset into cash without loss"},
                            {"term": "Essential burn", "meaning": "Minimum monthly spending required to cover core needs"},
                        ],
                    },
                },
                {
                    "id": "node_fin_3",
                    "title": "SIP & Compounding Superpower",
                    "minutes": 5,
                    "goal": "See how small steady monthly investments outgrow late lump sums over time.",
                    "key_phrase": "Time in market beats timing market",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Starting a ₹5,000/month SIP 10 years earlier often beats investing ₹15,000/month later!",
                        "explanation": "A Systematic Investment Plan (SIP) invests a fixed amount every month automatically, buying more units when prices dip and fewer when prices rise (Rupee Cost Averaging). Because compounding grows exponentially with time `n` in `(1 + r)^n`, early years do the quiet heavy lifting.",
                        "analogy": "Compounding is a snowball rolling down a long hill — the length of the hill (time) matters even more than how big the ball starts.",
                        "example": "₹5,000/mo @ 12% for 25 yrs -> ~₹94.8 Lakhs\n₹10,000/mo @ 12% for 15 yrs -> ~₹50.5 Lakhs (half as much, double the monthly effort!)",
                        "drill_question": "Why does Rupee Cost Averaging make monthly SIPs less stressful than guessing market tops?",
                        "key_terms": [
                            {"term": "SIP", "meaning": "Automated fixed-amount monthly investment"},
                            {"term": "Compounding", "meaning": "Earning returns on both principal and past returns"},
                            {"term": "Rupee Cost Averaging", "meaning": "Buying more units automatically when prices dip"},
                        ],
                    },
                },
                {
                    "id": "node_fin_4",
                    "title": "Inflation & Real Returns",
                    "minutes": 5,
                    "goal": "Compare nominal interest rates against rising everyday prices cleanly.",
                    "key_phrase": "Real return equals return minus inflation",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "A 6% savings return when inflation is 7% actually shrinks your buying power every single year!",
                        "explanation": "Nominal return is the number printed on your bank statement; Real Return is what's left after subtracting inflation (Real ≈ Nominal − Inflation). Money sitting idle in a 3% account loses purchasing power quietly over decades, which is why long-term goals need inflation-beating assets.",
                        "analogy": "Inflation is a slow treadmill walking backward — you must walk faster than the belt just to move forward.",
                        "example": "FD Nominal Return: 6.5%\nInflation: 5.5%\nReal Return before tax: ~1.0% (and near 0% after tax!)",
                        "drill_question": "If an investment earns 11% and inflation is 6%, what is your approximate real return?",
                        "key_terms": [
                            {"term": "Inflation", "meaning": "Steady rise in everyday prices over time"},
                            {"term": "Nominal Return", "meaning": "Headline percentage gain before inflation"},
                            {"term": "Real Return", "meaning": "True purchasing-power gain after inflation"},
                        ],
                    },
                },
                {
                    "id": "node_fin_5",
                    "title": "Good Debt vs Expensive Debt",
                    "minutes": 6,
                    "goal": "Prioritize paying off 36% APR credit balances before chasing 12% returns.",
                    "key_phrase": "Clear expensive debt before chasing gains",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Paying off a 36% credit card balance is a guaranteed, tax-free 36% return!",
                        "explanation": "Not all debt is equal: low-interest education or home loans can build future earning power or assets, while revolving credit card debt at 30–42% APR compounds against you viciously. Use the Avalanche method (pay minimums on all, throw every extra rupee at the highest-APR debt) to save the most interest.",
                        "analogy": "Trying to invest while carrying 36% credit card debt is like bailing water out of a boat with a teacup while a firehose pours in.",
                        "example": "Card A: ₹40,000 @ 36% APR\nLoan B: ₹1,00,000 @ 11% APR\nAvalanche target: Wipe Card A first — guaranteed 36% saved!",
                        "drill_question": "Why does paying off high-interest credit card debt beat investing in a 12% mutual fund?",
                        "key_terms": [
                            {"term": "APR", "meaning": "Annual Percentage Rate charged on borrowed money"},
                            {"term": "Debt Avalanche", "meaning": "Paying highest-interest debt first to minimize cost"},
                            {"term": "Minimum Due Trap", "meaning": "Paying only minimum keeps principal compounding"},
                        ],
                    },
                },
                {
                    "id": "node_fin_6",
                    "title": "Asset Allocation & Diversification",
                    "minutes": 6,
                    "goal": "Balance equity growth, debt stability, and gold so one crash never sinks you.",
                    "key_phrase": "Never put all eggs in one asset",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Diversification means when one part of your portfolio has a bad year, another part steadies the ship.",
                        "explanation": "Asset allocation divides your money across Equity (high long-term growth, bumpy short-term), Debt/Bonds (steady cushion), and Cash/Gold. Index funds give instant diversification across 50–500 companies for tiny fees, beating most active stock-picking over 10+ years.",
                        "analogy": "A balanced cricket team needs both aggressive openers (equity) and dependable middle-order anchors (debt).",
                        "example": "5-Year+ Goal Sample: 70% Nifty 50 Index Fund · 20% Short-Term Debt · 10% Sovereign Gold",
                        "drill_question": "Why do low-cost index funds often beat picking 2 or 3 individual stocks for beginners?",
                        "key_terms": [
                            {"term": "Asset Allocation", "meaning": "Mix of equity, debt, and cash matching your horizon"},
                            {"term": "Index Fund", "meaning": "Low-fee fund tracking a broad market index"},
                            {"term": "Rebalancing", "meaning": "Periodically restoring your target asset mix"},
                        ],
                    },
                },
                {
                    "id": "node_fin_7",
                    "title": "Term Insurance & Tax-Smart Habits",
                    "minutes": 6,
                    "goal": "Separate pure protection from investing so your family and wealth both stay safe.",
                    "key_phrase": "Keep insurance and investing separate",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Mixing insurance and investment in one policy usually gives you weak coverage AND weak returns.",
                        "explanation": "Buy pure Term Life Insurance (10–15× annual income) only if people depend on your income, plus solid Health Insurance so medical bills never wipe out your savings. Invest the rest separately in transparent, low-fee funds rather than locked-in endowment plans.",
                        "analogy": "Buy a great umbrella for rain (insurance) and a great bicycle for travel (investments) — a combined umbrella-bicycle does neither well.",
                        "example": "Pure Term Cover ₹1 Cr (~₹10k/yr) + Separate SIP = far higher coverage & wealth than a ₹1L/yr mixed policy.",
                        "drill_question": "Why is separating pure term insurance from investments almost always better than bundled policies?",
                        "key_terms": [
                            {"term": "Term Insurance", "meaning": "Pure low-cost life cover with no investment mix"},
                            {"term": "Health Cover", "meaning": "Protects savings from sudden hospital expenses"},
                            {"term": "Expense Ratio", "meaning": "Annual fee percentage charged by a fund"},
                        ],
                    },
                },
            ],
            "vocab": [
                ("Pay Yourself First", "Automate savings immediately on payday before spending", "pey yor-self furst", "पहले खुद को भुगतान", "Auto-SIP on the 2nd of every month", 2.5, 2, 1, 0),
                ("Liquidity", "Speed & ease of turning an asset into cash safely", "li-kwi-di-tee", "तरलता", "Savings account has high liquidity", 2.5, 0, 0, 0),
                ("Compounding", "Earning returns on both principal and past returns", "kom-pown-ding", "चक्रवृद्धि ब्याज", "Time multiplies small monthly SIPs", 2.6, 4, 2, 1),
                ("Real Return", "Investment return minus inflation rate", "reel ri-turn", "वास्तविक प्रतिफल", "10% gain - 6% inflation = 4% real", 2.4, 0, 0, 0),
                ("Debt Avalanche", "Paying highest-APR debt first to save maximum interest", "det a-va-lanch", "उच्च ब्याज ऋण पहले", "Clear 36% card before 10% loan", 2.5, 0, 0, 0),
                ("Index Fund", "Low-cost fund tracking a broad market basket", "in-deks fund", "इंडेक्स फंड", "Nifty 50 index fund for 10+ yrs", 2.5, 0, 0, 0),
                ("Term Insurance", "Pure life protection separate from investments", "turm in-shoor-ans", "टर्म इंश्योरेंस", "10-15x annual income cover", 2.5, 0, 0, 0),
            ],
            "tutor": [
                ("assistant", "Namaste money-builder! Quick brain teaser: If you invest ₹5,000/month starting at age 22 vs ₹10,000/month starting at age 32, who usually ends up with more at 55?", ["Hint about compounding", "Why does early win?", "Show a simple rule"]),
            ],
            "attempts": [
                ("node_fin_1", "text", "Why does automating 20% savings beat saving leftovers?", "Because humans spend what sits visible in their account; automating builds wealth silently.", 89, 53, {
                    "strengths": "Spot-on behavioral insight — removing friction beats willpower every time!",
                    "improvement": "Bonus points if you pair it with setting up a separate goal account so you don't dip into it.",
                    "model_answer": "Automation removes monthly willpower friction and counters Parkinson's Law of spending whatever balance looks available.",
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.89, "false": 0.11}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.04, "practice_aloud": 0.06, "spaced_cards": 0.16, "advance": 0.74}}, "fluency_tier": {"type": "score", "answer": "strong", "probabilities": {"emerging": 0.03, "developing": 0.10, "strong": 0.54, "fluent": 0.33}}},
                }),
            ],
        },
        {
            "id": "track_tamil",
            "name": "Spoken Tamil",
            "level": "Beginner",
            "native_language": "ta-IN",
            "icon": "TA",
            "color": "#0D9488",
            "description": "Speak friendly everyday Tamil — from warm Vanakkam greetings to filter-coffee chats and directions.",
            "xp": 180,
            "nodes": [
                {
                    "id": "node_ta_1",
                    "title": "Vanakkam & Polite Basics",
                    "minutes": 4,
                    "goal": "Greet anyone warmly in Tamil and ask how they are doing.",
                    "key_phrase": "வணக்கம்! எப்படி இருக்கீங்க?",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=2)).isoformat() + "T10:00:00+00:00",
                    "lesson": {
                        "hook": "Adding '-ங்க' (-nga) to the end of Tamil words is like adding an instant warm smile of respect!",
                        "explanation": "Start with 'வணக்கம்' (Vanakkam) for any time of day. Ask 'எப்படி இருக்கீங்க?' (Eppadi irukkeenga? — How are you?) and reply 'நல்லா இருக்கேன், நன்றி!' (Nalla irukken, nandri! — I'm doing well, thank you!). Notice how '-ங்க' keeps the tone polite for elders, shopkeepers, and new friends.",
                        "analogy": "Think of '-ங்க' (-nga) in Tamil like 'ji' in Hindi — one tiny suffix makes every sentence sound respectful and welcoming.",
                        "example": "A: வணக்கம் சார்! எப்படி இருக்கீங்க? (Vanakkam sir! Eppadi irukkeenga?)\nB: நல்லா இருக்கேன், நன்றி! நீங்க? (Nalla irukken, nandri! Neenga?)",
                        "drill_question": "How do you greet someone in Tamil and say 'I am doing well, thank you'?",
                        "key_terms": [
                            {"term": "வணக்கம்", "meaning": "Warm hello / greetings (Vanakkam)"},
                            {"term": "எப்படி இருக்கீங்க?", "meaning": "How are you? polite (Eppadi irukkeenga?)"},
                            {"term": "நல்லா இருக்கேன்", "meaning": "I am good (Nalla irukken)"},
                            {"term": "நன்றி", "meaning": "Thank you (Nandri)"},
                        ],
                    },
                },
                {
                    "id": "node_ta_2",
                    "title": "Filter Coffee & Tiffin Orders",
                    "minutes": 5,
                    "goal": "Order crispy dosa, idli, and filter coffee with custom sugar or spice.",
                    "key_phrase": "ஒரு ஃபில்டர் காபி கொடுங்க",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Two magic words — 'வேணும்' (want) and 'கொடுங்க' (please give) — unlock every South Indian tiffin counter!",
                        "explanation": "Say 'ஒரு மசாலா தோசை கொடுங்க' (Oru masala dosa kodunga — please give one masala dosa). For less sugar in coffee, say 'சர்க்கரை கம்மியா போடுங்க' (Sarkarai kammiya podunga). To say you don't want something, use 'வேண்டாம்' (vendaam).",
                        "analogy": "'கொடுங்க' (kodunga) is your friendly counter key — polite, natural, and understood everywhere.",
                        "example": "அண்ணா, ஒரு ஃபில்டர் காபி கொடுங்க — சர்க்கரை கம்மியா!\n(Anna, oru filter coffee kodunga — sarkarai kammiya!)",
                        "drill_question": "How do you politely ask for one plate of idli in Tamil?",
                        "key_terms": [
                            {"term": "கொடுங்க", "meaning": "Please give (kodunga)"},
                            {"term": "வேணும்", "meaning": "I want / need (venum)"},
                            {"term": "கம்மியா", "meaning": "A little less (kammiya)"},
                        ],
                    },
                },
                {
                    "id": "node_ta_3",
                    "title": "Asking Prices & Numbers",
                    "minutes": 5,
                    "goal": "Ask how much something costs and handle common market numbers.",
                    "key_phrase": "இது எவ்வளவு?",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Just two words — 'இது எவ்வளவு?' (Idhu evvalavu?) — let you ask the price of anything!",
                        "explanation": "'இது' means 'this', and 'எவ்வளவு' means 'how much'. If it feels pricey, smile and ask 'கொஞ்சம் குறைச்சுக் கொடுங்க' (Konjam kuraichu kodunga — please reduce a little). Common numbers: பத்து (10 - pathu), ஐம்பது (50 - aimbadhu), நூறு (100 - nooru).",
                        "analogy": "'இது எவ்வளவு?' is your universal price-tag scanner in spoken Tamil.",
                        "example": "A: இந்த மாம்பழம் எவ்வளவு? (Indha maambazham evvalavu?)\nB: நூறு ரூபாய்! (Nooru roobai!)",
                        "drill_question": "How do you ask 'How much is this?' in Tamil?",
                        "key_terms": [
                            {"term": "எவ்வளவு?", "meaning": "How much? (evvalavu)"},
                            {"term": "நூறு ரூபாய்", "meaning": "One hundred rupees (nooru roobai)"},
                            {"term": "கொஞ்சம்", "meaning": "A little bit (konjam)"},
                        ],
                    },
                },
                {
                    "id": "node_ta_4",
                    "title": "Directions & Auto Rides",
                    "minutes": 5,
                    "goal": "Guide an auto or cab with left, right, straight, and stop cues.",
                    "key_phrase": "நேரா போங்க, அப்புறம் இடது பக்கம்",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Master 'நேரா' (straight), 'இடது' (left), 'வலது' (right), and 'நிறுத்துங்க' (stop) to navigate Chennai or Madurai with ease!",
                        "explanation": "Tell the driver 'நேரா போங்க' (Nera ponga — go straight). Turn left with 'இடது பக்கம் திரும்புங்க' (Idadhu pakkam thirumbunga) and right with 'வலது பக்கம் திரும்புங்க'. Stop smoothly with 'இங்கே நிறுத்துங்க' (Inge nirutthunga).",
                        "analogy": "Think of 'போங்க' (go), 'திரும்புங்க' (turn), and 'நிறுத்துங்க' (stop) as three polite steering buttons.",
                        "example": "நேரா போங்க, சிக்னல் கிட்ட இடது பக்கம் திரும்புங்க, இங்கே நிறுத்துங்க!\n(Nera ponga, signal kitta idadhu pakkam thirumbunga, inge nirutthunga!)",
                        "drill_question": "How do you tell a driver 'Go straight and stop here' in Tamil?",
                        "key_terms": [
                            {"term": "நேரா போங்க", "meaning": "Go straight (nera ponga)"},
                            {"term": "இடது பக்கம்", "meaning": "Left side (idadhu pakkam)"},
                            {"term": "நிறுத்துங்க", "meaning": "Please stop (nirutthunga)"},
                        ],
                    },
                },
                {
                    "id": "node_ta_5",
                    "title": "Time, Today & Tomorrow",
                    "minutes": 5,
                    "goal": "Schedule plans using today, tomorrow, morning, and evening.",
                    "key_phrase": "நாளைக்கு காலைல பார்க்கலாம்",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "End any plan with 'பார்க்கலாம்' (paarkkalaam — see you / let's see) to sound like a native Tamil speaker!",
                        "explanation": "Use 'இன்னைக்கு' (innaikku — today) and 'நாளைக்கு' (naalaikku — tomorrow). Add 'காலைல' (kaalaila — in the morning) or 'சாயந்திரம்' (saayandhiram — in the evening) to set a friendly meetup.",
                        "analogy": "'நாளைக்கு பார்க்கலாம்' is the Tamil twin of 'See you tomorrow!'",
                        "example": "நாளைக்கு சாயந்திரம் காபி குடிக்கப் போகலாம்!\n(Naalaikku saayandhiram coffee kudikka pogalaam!)",
                        "drill_question": "How do you say 'See you tomorrow morning' in Tamil?",
                        "key_terms": [
                            {"term": "இன்னைக்கு", "meaning": "Today (innaikku)"},
                            {"term": "நாளைக்கு", "meaning": "Tomorrow (naalaikku)"},
                            {"term": "பார்க்கலாம்", "meaning": "See you (paarkkalaam)"},
                        ],
                    },
                },
                {
                    "id": "node_ta_6",
                    "title": "Polite Questions & Help",
                    "minutes": 5,
                    "goal": "Ask where something is and request help politely.",
                    "key_phrase": "கொஞ்சம் உதவி பண்ணுங்க",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Pair 'எங்கே இருக்கு?' (where is it?) with any place name to find your way anywhere in Tamil Nadu.",
                        "explanation": "Start politely with 'மன்னிச்சுக்கோங்க' (Mannichukkonga — excuse me). Ask 'மெட்ரோ ஸ்டேஷன் எங்கே இருக்கு?' (Where is the metro station?). If you don't understand something, say 'புரியல, மெதுவா சொல்லுங்க' (Puriyala, medhuva sollunga — I didn't catch that, please speak slowly).",
                        "analogy": "'மெதுவா சொல்லுங்க' (speak slowly) is every language learner's best superpower.",
                        "example": "மன்னிச்சுக்கோங்க, ரயில்வே ஸ்டேஷன் எங்கே இருக்கு?\n(Mannichukkonga, railway station enge irukku?)",
                        "drill_question": "How do you politely ask someone to speak a little more slowly in Tamil?",
                        "key_terms": [
                            {"term": "எங்கே இருக்கு?", "meaning": "Where is it? (enge irukku?)"},
                            {"term": "புரியல", "meaning": "I didn't understand (puriyala)"},
                            {"term": "மெதுவா சொல்லுங்க", "meaning": "Please speak slowly (medhuva sollunga)"},
                        ],
                    },
                },
                {
                    "id": "node_ta_7",
                    "title": "Warm Compliments & Farewell",
                    "minutes": 6,
                    "goal": "Compliment food, hospitality, and wrap up conversations warmly.",
                    "key_phrase": "சாப்பாடு ரொம்ப நல்லா இருக்கு!",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Saying 'ரொம்ப நல்லா இருக்கு!' (Romba nalla irukku — It's really great!) lights up every host's face.",
                        "explanation": "'ரொம்ப' (romba) means 'very'. Combine it with 'நல்லா இருக்கு' (it is good) for food, music, or places, and 'சந்தோஷம்' (sandhosham — happy) when parting: 'உங்களைப் பார்த்ததுல ரொம்ப சந்தோஷம்!' (So happy to meet you!).",
                        "analogy": "'ரொம்ப' is your volume knob for enthusiasm in Tamil!",
                        "example": "சாப்பாடு ரொம்ப நல்லா இருக்கு! மிக்க நன்றி!\n(Saappaadu romba nalla irukku! Mikka nandri!)",
                        "drill_question": "How do you say 'The food is really delicious, thank you!' in Tamil?",
                        "key_terms": [
                            {"term": "ரொம்ப நல்லா இருக்கு", "meaning": "It is very good (romba nalla irukku)"},
                            {"term": "சாப்பாடு", "meaning": "Food / meal (saappaadu)"},
                            {"term": "சந்தோஷம்", "meaning": "Happiness / glad (sandhosham)"},
                        ],
                    },
                },
            ],
            "vocab": [
                ("வணக்கம்", "Warm respectful hello", "va-nak-kam", "வணக்கம்", "வணக்கம், உள்ளே வாங்க!", 2.5, 4, 2, -1),
                ("எப்படி இருக்கீங்க?", "How are you? (polite)", "ep-pa-di i-ruk-keen-ga", "எப்படி இருக்கீங்க?", "வணக்கம் அண்ணா, எப்படி இருக்கீங்க?", 2.5, 2, 1, 0),
                ("நன்றி", "Thank you", "nan-dri", "நன்றி", "உதவிக்கு மிக்க நன்றி!", 2.6, 5, 2, 0),
                ("கொடுங்க", "Please give", "ko-dun-ga", "கொடுங்க", "ஒரு காபி கொடுங்க.", 2.5, 0, 0, 0),
                ("இது எவ்வளவு?", "How much is this?", "i-dhu ev-va-la-vu", "இது எவ்வளவு?", "இந்தப் புத்தகம் எவ்வளவு?", 2.5, 0, 0, 0),
                ("நேரா போங்க", "Go straight", "ne-raa pon-ga", "நேரா போங்க", "அங்கே இருந்து நேரா போங்க.", 2.5, 0, 0, 0),
                ("ரொம்ப நல்லா இருக்கு", "It is very good", "rom-ba nal-laa i-ruk-ku", "ரொம்ப நல்லா இருக்கு", "இந்த தோசை ரொம்ப நல்லா இருக்கு!", 2.5, 0, 0, 0),
            ],
            "tutor": [
                ("assistant", "வணக்கம்! Welcome to Spoken Tamil! Ready to order your first filter coffee? How would you make 'கொடு' (give) sound polite at a café?", ["Hint about -ங்க", "Show an example", "Say it aloud"]),
            ],
            "attempts": [
                ("node_ta_1", "text", "Greet someone warmly in Tamil and ask how they are.", "Vanakkam! Eppadi irukkeenga? Nalla irukken, nandri.", 91, 55, {
                    "strengths": "Natural polite '-nga' ending and warm greeting!",
                    "improvement": "Try practicing aloud with Bulbul TTS to nail the retroflex 'ற/ழ' rhythm.",
                    "model_answer": "வணக்கம்! எப்படி இருக்கீங்க? நான் நல்லா இருக்கேன், நன்றி!",
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.90, "false": 0.10}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.04, "practice_aloud": 0.12, "spaced_cards": 0.14, "advance": 0.70}}, "fluency_tier": {"type": "score", "answer": "strong", "probabilities": {"emerging": 0.03, "developing": 0.10, "strong": 0.55, "fluent": 0.32}}},
                }),
            ],
        },
        {
            "id": "track_ai",
            "name": "Applied AI & Prompting",
            "level": "Intermediate",
            "native_language": "hi-IN",
            "icon": "AI",
            "color": "#6366F1",
            "description": "Design reliable LLM apps with structured JSON, RAG grounding, tool calling, and Sarvam AI evals.",
            "xp": 210,
            "nodes": [
                {
                    "id": "node_ai_1",
                    "title": "Role, Task, Constraints & Format",
                    "minutes": 5,
                    "goal": "Write crisp prompts that cut hallucinations and lock output structure.",
                    "key_phrase": "Specify role constraints and output schema",
                    "status": "completed",
                    "completed_at": (today - timedelta(days=1)).isoformat() + "T14:10:00+00:00",
                    "lesson": {
                        "hook": "Vague prompts get vague guesses — a 4-part prompt template makes LLM outputs 3× more consistent!",
                        "explanation": "Every production prompt has four pillars: Role (who the model is), Task (exact goal), Constraints (what NOT to do, length, tone), and Output Format (JSON schema or bullet template). Putting format rules at the end of the system prompt keeps models anchored.",
                        "analogy": "Writing a prompt without constraints is like telling a chef 'make food' instead of 'make a 5-minute spicy paneer wrap with no mayo'.",
                        "example": "System: You are a concise SQL tutor. Explain in 2 sentences, give 1 query, and return JSON {\"explanation\": str, \"sql\": str}.",
                        "drill_question": "What are the 4 core parts of a reliable production prompt?",
                        "key_terms": [
                            {"term": "System Prompt", "meaning": "Top-level rules setting persona, constraints, and schema"},
                            {"term": "Output Schema", "meaning": "Exact JSON keys and types expected from the model"},
                            {"term": "Negative Constraint", "meaning": "Explicit rule telling the model what to avoid"},
                        ],
                    },
                },
                {
                    "id": "node_ai_2",
                    "title": "Structured JSON & Few-Shot Examples",
                    "minutes": 6,
                    "goal": "Use `response_format` and 2-3 few-shot examples for rock-solid parsing.",
                    "key_phrase": "Show two examples instead of ten rules",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Two concrete input-output examples teach edge-case formatting better than a wall of prose!",
                        "explanation": "Pair `response_format={'type': 'json_object'}` (like in Sarvam 105B) with 2–3 diverse Few-Shot examples showing exact field names and edge cases. Always validate parsed JSON with Pydantic on the backend and keep a safe fallback if a field is missing.",
                        "analogy": "Few-shot examples are like showing two solved sample problems before a quiz — the pattern clicks instantly.",
                        "example": "client.chat.completions(\n    model='sarvam-105b',\n    messages=[...],\n    reasoning_effort='none',\n    response_format={'type': 'json_object'}\n)",
                        "drill_question": "Why should you still validate LLM JSON with Pydantic even when using `response_format`?",
                        "key_terms": [
                            {"term": "Few-Shot Prompting", "meaning": "Providing 2-3 sample input/output pairs in the prompt"},
                            {"term": "JSON Mode", "meaning": "Constraining model output to valid JSON syntax"},
                            {"term": "Pydantic Validation", "meaning": "Runtime schema check ensuring types & bounds"},
                        ],
                    },
                },
                {
                    "id": "node_ai_3",
                    "title": "RAG & FTS5 Grounding",
                    "minutes": 6,
                    "goal": "Ground model answers in your own SQLite FTS5 or vector search results.",
                    "key_phrase": "Retrieve first then generate with citations",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Instead of hoping the model memorized your docs, retrieve the top 4 matching snippets and hand them over!",
                        "explanation": "Retrieval-Augmented Generation (RAG) searches your database (like SQLite FTS5 BM25 or embeddings) for the most relevant chunks, injects them into the prompt context, and instructs the model to answer using only those facts. This slashes hallucinations and keeps answers fresh.",
                        "analogy": "RAG turns a closed-book memory test into an open-book exam where the student cites the exact page.",
                        "example": "hits = db.search_academy(user_query, limit=4)\ncontext = '\\n'.join(h['content'] for h in hits)\n# Pass context into system prompt!",
                        "drill_question": "How does RAG reduce hallucinations compared to calling an LLM with no retrieved context?",
                        "key_terms": [
                            {"term": "RAG", "meaning": "Retrieval-Augmented Generation using external context"},
                            {"term": "FTS5 BM25", "meaning": "Fast SQLite full-text keyword ranking algorithm"},
                            {"term": "Grounding", "meaning": "Anchoring model claims to retrieved source snippets"},
                        ],
                    },
                },
                {
                    "id": "node_ai_4",
                    "title": "Tool Calling & Agent Loops",
                    "minutes": 7,
                    "goal": "Let models call typed functions safely with bounded retries and verification.",
                    "key_phrase": "Models decide what to call code executes safely",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "An LLM with tools stops guessing math or live prices — it calls your verified Python function instead!",
                        "explanation": "In Tool Calling, you describe functions (name, parameters, JSON schema) to the model. The model emits a structured tool call; your code validates permissions, runs the function, and feeds the result back. Always cap loop iterations and sanitize inputs.",
                        "analogy": "The model is a pilot requesting instrument readings, while your backend code is the flight computer executing safe checks.",
                        "example": "tools = [{'type': 'function', 'function': {'name': 'lookup_vocab', 'parameters': {'type': 'object', 'properties': {'term': {'type': 'string'}}}}}]",
                        "drill_question": "Why should your backend validate tool arguments before executing a tool call?",
                        "key_terms": [
                            {"term": "Tool Schema", "meaning": "JSON specification of a callable function's inputs"},
                            {"term": "Agent Loop", "meaning": "Reason -> Call Tool -> Observe Result -> Repeat"},
                            {"term": "Max Iterations", "meaning": "Safety cap preventing infinite agent loops"},
                        ],
                    },
                },
                {
                    "id": "node_ai_5",
                    "title": "Evals & Calibrated Decisions (Prism)",
                    "minutes": 6,
                    "goal": "Replace vibes-based testing with calibrated probability checks and eval suites.",
                    "key_phrase": "Measure accuracy with calibrated probabilities",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "Don't ship prompts on vibes — use calibrated decision models like Sarvam Prism to measure confidence!",
                        "explanation": "Decision models like `sarvam-prism` return calibrated probability distributions for `noul` (yes/no), `choice`, and `score` questions rather than brittle free-text. Combine Prism checks with golden test cases so prompt edits never silently break edge cases.",
                        "analogy": "Prism is like a calibrated thermometer with exact confidence readings instead of guessing 'feels warm'.",
                        "example": "client.decisions.create(model='sarvam-prism', state=text, questions={'ready': {'type': 'noul', ...}})",
                        "drill_question": "What advantage do calibrated probability outputs have over a plain text 'Yes/No' LLM reply?",
                        "key_terms": [
                            {"term": "Sarvam Prism", "meaning": "System-1 decision model returning calibrated probabilities"},
                            {"term": "Golden Dataset", "meaning": "Curated test cases run on every prompt change"},
                            {"term": "Calibration", "meaning": "Confidence score matching real-world likelihood"},
                        ],
                    },
                },
                {
                    "id": "node_ai_6",
                    "title": "Multilingual Voice Pipelines",
                    "minutes": 6,
                    "goal": "Chain Saaras STT, Sarvam 105B, Mayura Translate, and Bulbul TTS with caching.",
                    "key_phrase": "Cache TTS audio for instant zero-latency replay",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "A great voice tutor feels instant when you cache Bulbul TTS clips by SHA-256 hash!",
                        "explanation": "A complete Indian-language voice loop flows: Mic Audio -> Saaras v4 STT (with `keyterms` boosting) -> Sarvam 105B reasoning -> Mayura Translate + Transliterate -> Bulbul v3 TTS. Hashing `(lang, speaker, text)` in SQLite makes repeat playbacks instantaneous and cuts API cost.",
                        "analogy": "Caching TTS clips is like keeping your favorite songs downloaded locally instead of re-streaming every replay.",
                        "example": "key = sha256(f'{lang}|{speaker}|{text}')\nif cached := db.get_cached_audio(key): return cached",
                        "drill_question": "Why does passing `keyterms` to Saaras STT improve voice practice accuracy?",
                        "key_terms": [
                            {"term": "Saaras v4", "meaning": "Sarvam speech-to-text model with keyterm support"},
                            {"term": "Bulbul v3", "meaning": "Sarvam natural Indic text-to-speech model"},
                            {"term": "SHA-256 Audio Cache", "meaning": "Content-addressed cache for instant TTS replay"},
                        ],
                    },
                },
                {
                    "id": "node_ai_7",
                    "title": "Production Safety & Cost Guardrails",
                    "minutes": 7,
                    "goal": "Protect keys, redact logs, bound token budgets, and build graceful fallbacks.",
                    "key_phrase": "Never log keys and always bound tokens",
                    "status": "active",
                    "completed_at": None,
                    "lesson": {
                        "hook": "One leaked API key or unbounded `max_tokens` loop can burn a month's budget overnight!",
                        "explanation": "Load secrets strictly from environment/`.env`, redact `sk_...` patterns from error messages before returning them to the UI, set sensible `max_tokens` and input length limits, and design graceful fallbacks when an upstream API is temporarily busy.",
                        "analogy": "Guardrails on a mountain road don't slow down good drivers — they prevent one slip from becoming a disaster.",
                        "example": "msg = re.sub(r'sk_[A-Za-z0-9_]{8,}', '[REDACTED]', str(exc))",
                        "drill_question": "Name two essential guardrails when exposing an LLM-backed FastAPI endpoint to users.",
                        "key_terms": [
                            {"term": "Secret Redaction", "meaning": "Stripping API keys from logs and error responses"},
                            {"term": "Token Budget", "meaning": "Capping input length and max_tokens per request"},
                            {"term": "Graceful Fallback", "meaning": "Safe backup response when an upstream call fails"},
                        ],
                    },
                },
            ],
            "vocab": [
                ("System Prompt", "Top-level instructions setting role, rules, and output schema", "sis-tem prompt", "सिस्टम प्रॉम्प्ट", "Set JSON schema in system prompt", 2.5, 3, 1, -1),
                ("Few-Shot", "Showing 2-3 example input/output pairs inside the prompt", "fyoo-shot", "फ़्यू-शॉट उदाहरण", "Include 2 JSON examples", 2.5, 0, 0, 0),
                ("RAG", "Retrieval-Augmented Generation grounded in your own docs", "rag", "रिट्रीवल ऑगमेंटेड जनरेशन", "FTS5 hits -> LLM context", 2.6, 4, 2, 0),
                ("Sarvam Prism", "Decision model returning calibrated noul/choice/score probabilities", "sar-vam priz-um", "सर्वम प्रिज़्म", "client.decisions.create(model='sarvam-prism')", 2.5, 0, 0, 0),
                ("Saaras STT", "Sarvam speech-to-text model supporting 23 languages & keyterms", "saa-ras", "सारस स्पीच-टू-टेक्स्ट", "model='saaras:v4', mode='transcribe'", 2.5, 0, 0, 0),
                ("Bulbul TTS", "Sarvam natural Indic voice synthesis model", "bul-bul", "बुलबुल टीटीएस", "model='bulbul:v3', enable_preprocessing=True", 2.5, 0, 0, 0),
                ("Token Budget", "Capping input size and max_tokens to control cost & latency", "toh-ken bu-jet", "टोकन बजट", "max_tokens=2200", 2.5, 0, 0, 0),
            ],
            "tutor": [
                ("assistant", "Welcome to Applied AI & Prompting! Suppose a user asks your tutor a question about a private PDF. Why is RAG with FTS5 better than stuffing the entire 200-page PDF into every prompt?", ["Hint about context & cost", "How does FTS5 help?", "Give an analogy"]),
            ],
            "attempts": [
                ("node_ai_1", "text", "What are the 4 core parts of a reliable production prompt?", "Role, clear Task, Constraints (what to avoid/length), and exact Output Format like JSON.", 93, 58, {
                    "strengths": "Crisp, complete breakdown of all four production prompt pillars!",
                    "improvement": "Try pairing your JSON format rule with `response_format={'type': 'json_object'}` in Sarvam 105B.",
                    "model_answer": "Define Role, Task, Constraints, and Output Schema (validated with Pydantic).",
                    "prism": {"ready_next_lesson": {"type": "noul", "answer": True, "probabilities": {"true": 0.93, "false": 0.07}}, "study_prescription": {"type": "choice", "answer": "advance", "probabilities": {"review_basics": 0.03, "practice_aloud": 0.07, "spaced_cards": 0.14, "advance": 0.76}}, "fluency_tier": {"type": "score", "answer": "fluent", "probabilities": {"emerging": 0.02, "developing": 0.07, "strong": 0.45, "fluent": 0.46}}},
                }),
            ],
        },
    ]

    for t in tracks_data:
        done_count = sum(1 for n in t["nodes"] if n["status"] == "completed")
        conn.execute(
            """
            INSERT INTO skill_tracks
                (id, name, level, native_language, icon, color, description, xp, total_nodes, completed_nodes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                t["id"], t["name"], t["level"], t["native_language"], t["icon"],
                t["color"], t["description"], t["xp"], len(t["nodes"]), done_count, now, now,
            ),
        )
        _index_fts(conn, "track", t["id"], t["id"], t["name"], t["name"], f"{t['level']} {t['description']}")

        for idx, n in enumerate(t["nodes"], start=1):
            conn.execute(
                """
                INSERT INTO lesson_nodes
                    (id, track_id, order_num, title, minutes, goal, key_phrase, status, lesson_json, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    n["id"], t["id"], idx, n["title"], n["minutes"], n["goal"],
                    n["key_phrase"], n["status"], json.dumps(n["lesson"], ensure_ascii=False), n["completed_at"],
                ),
            )
            les = n["lesson"] or {}
            fts_content = " ".join([
                n["goal"], n["key_phrase"],
                str(les.get("hook", "")), str(les.get("explanation", "")), str(les.get("analogy", "")),
            ])
            _index_fts(conn, "lesson", n["id"], t["id"], t["name"], n["title"], fts_content)

        for term, meaning, translit, native_s, usage, ease, interval, reps, due_offset in t["vocab"]:
            vid = new_id("voc")
            due_date = (today + timedelta(days=due_offset)).isoformat() + "T00:00:00+00:00"
            conn.execute(
                """
                INSERT INTO vocabulary_cards
                    (id, track_id, term, meaning, transliteration, native_script, example_usage,
                     ease, interval_days, repetitions, lapses, due_at, last_reviewed_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid, t["id"], term, meaning, translit, native_s, usage,
                    ease, interval, reps, 0, due_date,
                    (today - timedelta(days=1)).isoformat() + "T12:00:00+00:00" if reps > 0 else None,
                    now,
                ),
            )
            _index_fts(conn, "vocab", vid, t["id"], t["name"], term, f"{meaning} {translit} {native_s} {usage}")

        for role, content, chips in t["tutor"]:
            mid = new_id("msg")
            conn.execute(
                """
                INSERT INTO tutor_messages (id, track_id, role, content, hint_chips_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (mid, t["id"], role, content, json.dumps(chips, ensure_ascii=False), now),
            )
            _index_fts(conn, "tutor", mid, t["id"], t["name"], f"Tutor ({role})", content)

        for node_id, mode, q, ans, score, xp_earned, fb in t["attempts"]:
            aid = new_id("att")
            conn.execute(
                """
                INSERT INTO practice_attempts
                    (id, track_id, node_id, mode, question, answer, score, xp_earned, feedback_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, t["id"], node_id, mode, q, ans, score, xp_earned, json.dumps(fb, ensure_ascii=False), now),
            )

    # Seed 30 days of realistic study logs across all 4 tracks (creates a lively heatmap + 7-day streak!)
    track_ids = [t["id"] for t in tracks_data]
    pattern = [
        (18, 55), (22, 68), (10, 32), (25, 80), (0, 0),
        (16, 48), (30, 96), (20, 62), (14, 44), (24, 76),
        (0, 0), (15, 45), (28, 88), (19, 58), (12, 36),
        (26, 82), (22, 70), (0, 0), (18, 54), (24, 78),
        (16, 52), (20, 64), (28, 92), (15, 48), (22, 72),
        (18, 56), (24, 80), (26, 84), (20, 66), (22, 74),
    ]
    for idx, (mins, xp) in enumerate(pattern):
        if mins == 0:
            continue
        day = today - timedelta(days=(len(pattern) - 1 - idx))
        tid = track_ids[idx % len(track_ids)]
        conn.execute(
            """
            INSERT INTO study_logs (id, track_id, minutes, xp, study_date, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (new_id("log"), tid, mins, xp, day.isoformat(), "Seeded micro-study session", day.isoformat() + "T18:00:00+00:00"),
        )


# ── Row Serializers ────────────────────────────────────────────────────────────

def _serialize_track(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "level": row["level"],
        "native_language": row["native_language"],
        "icon": row["icon"],
        "color": row["color"],
        "description": row["description"],
        "xp": int(row["xp"] or 0),
        "total_nodes": int(row["total_nodes"] or 0),
        "completed_nodes": int(row["completed_nodes"] or 0),
        "mastery_pct": round((int(row["completed_nodes"] or 0) / max(1, int(row["total_nodes"] or 1))) * 100),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _ensure_lesson_slides(title: str, lesson: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure every non-empty lesson has a rich 6-slide interactive deck."""
    if not isinstance(lesson, dict) or (not lesson.get("hook") and not lesson.get("explanation")):
        return lesson
    if isinstance(lesson.get("slides"), list) and len(lesson["slides"]) >= 4:
        return lesson
    terms = lesson.get("key_terms") or []
    terms_text = "\n".join(
        f"• {t.get('term', '')} — {t.get('meaning', '')}"
        for t in terms[:5]
        if isinstance(t, dict) and t.get("term")
    )
    example = str(lesson.get("example") or "").strip()
    explanation = str(lesson.get("explanation") or "").strip()
    drill = str(lesson.get("drill_question") or f"Summarize {title} in your own words.").strip()
    first_term = (
        f"{terms[0].get('term', '')} — {terms[0].get('meaning', '')}"
        if terms and isinstance(terms[0], dict)
        else title
    )
    enriched = dict(lesson)
    enriched["slides"] = [
        {
            "type": "hook",
            "badge": "Slide 1 · The Spark",
            "title": title,
            "body": str(lesson.get("hook") or "").strip(),
            "highlight": "Big Idea: Master one practical mental shift in under 5 minutes.",
        },
        {
            "type": "concept",
            "badge": "Slide 2 · Core Concept",
            "title": "How It Works",
            "body": explanation,
            "highlight": first_term,
        },
        {
            "type": "analogy",
            "badge": "Slide 3 · Mental Model",
            "title": "Everyday Analogy",
            "body": str(lesson.get("analogy") or "").strip(),
            "highlight": "Anchor this picture in memory whenever you use it.",
        },
        {
            "type": "example",
            "badge": "Slide 4 · Worked Example",
            "title": "See It in Action",
            "body": "Walk through this concrete example line by line, then try adapting it.",
            "highlight": example,
        },
        {
            "type": "check",
            "badge": "Slide 5 · Quick Check",
            "title": "Active Recall Pause",
            "body": drill,
            "check_question": drill,
            "check_answer": example.splitlines()[0] if example else explanation[:200],
        },
        {
            "type": "summary",
            "badge": "Slide 6 · Key Takeaways",
            "title": "Lock It In",
            "body": terms_text or f"You've unlocked {title}! Save key terms to your SM-2 deck or test yourself in Practice.",
            "highlight": "Next: Click Practice & Sarvam Prism to verify readiness!",
        },
    ]
    return enriched


def _serialize_node(row: sqlite3.Row) -> Dict[str, Any]:
    lesson = _ensure_lesson_slides(row["title"], _safe_json_loads(row["lesson_json"], {}))
    return {
        "id": row["id"],
        "track_id": row["track_id"],
        "order_num": int(row["order_num"]),
        "title": row["title"],
        "minutes": int(row["minutes"] or 5),
        "goal": row["goal"],
        "key_phrase": row["key_phrase"],
        "status": row["status"],
        "lesson": lesson,
        "completed_at": row["completed_at"],
    }


def _serialize_vocab(row: sqlite3.Row, track_name: str = "", track_icon: str = "") -> Dict[str, Any]:
    due_str = row["due_at"] or utc_now_iso()
    is_due = due_str[:10] <= today_str()
    return {
        "id": row["id"],
        "track_id": row["track_id"],
        "track_name": track_name or (row["track_name"] if "track_name" in row.keys() else ""),
        "track_icon": track_icon or (row["track_icon"] if "track_icon" in row.keys() else ""),
        "term": row["term"],
        "meaning": row["meaning"],
        "transliteration": row["transliteration"],
        "native_script": row["native_script"],
        "example_usage": row["example_usage"],
        "ease": round(float(row["ease"] or 2.5), 2),
        "interval_days": int(row["interval_days"] or 0),
        "repetitions": int(row["repetitions"] or 0),
        "lapses": int(row["lapses"] or 0),
        "due_at": due_str,
        "is_due": is_due,
        "last_reviewed_at": row["last_reviewed_at"],
        "created_at": row["created_at"],
    }


# ── Overview & Track CRUD ──────────────────────────────────────────────────────

def _compute_streak(conn: sqlite3.Connection) -> int:
    rows = conn.execute(
        "SELECT DISTINCT study_date FROM study_logs ORDER BY study_date DESC LIMIT 90"
    ).fetchall()
    dates = {r["study_date"] for r in rows}
    if not dates:
        return 0
    cursor = datetime.now().date()
    if cursor.isoformat() not in dates:
        cursor -= timedelta(days=1)
    streak = 0
    while cursor.isoformat() in dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def get_overview() -> Dict[str, Any]:
    with get_conn() as conn:
        track_rows = conn.execute(
            "SELECT * FROM skill_tracks ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        tracks = [_serialize_track(r) for r in track_rows]
        total_xp = sum(t["xp"] for t in tracks)
        level = (total_xp // 200) + 1
        level_pct = round(((total_xp % 200) / 200) * 100)
        due_vocab = conn.execute(
            "SELECT COUNT(*) FROM vocabulary_cards WHERE substr(due_at, 1, 10) <= ?",
            (today_str(),),
        ).fetchone()[0]
        total_vocab = conn.execute("SELECT COUNT(*) FROM vocabulary_cards").fetchone()[0]
        audio_cached = conn.execute("SELECT COUNT(*) FROM audio_cache").fetchone()[0]
        total_attempts = conn.execute("SELECT COUNT(*) FROM practice_attempts").fetchone()[0]
        today_xp = conn.execute(
            "SELECT COALESCE(SUM(xp), 0) FROM study_logs WHERE study_date = ?",
            (today_str(),),
        ).fetchone()[0]
        settings_rows = conn.execute("SELECT key, value FROM settings").fetchall()
        settings = {r["key"]: r["value"] for r in settings_rows}
        streak = _compute_streak(conn)

        return {
            "tracks": tracks,
            "stats": {
                "total_xp": total_xp,
                "level": level,
                "level_pct": level_pct,
                "xp_to_next": 200 - (total_xp % 200),
                "streak": streak,
                "today_xp": int(today_xp or 0),
                "daily_xp_goal": int(settings.get("daily_xp_goal", "120")),
                "due_vocab": int(due_vocab or 0),
                "total_vocab": int(total_vocab or 0),
                "audio_cached": int(audio_cached or 0),
                "total_attempts": int(total_attempts or 0),
                "completed_nodes": sum(t["completed_nodes"] for t in tracks),
                "total_nodes": sum(t["total_nodes"] for t in tracks),
            },
            "settings": settings,
        }


def list_tracks() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM skill_tracks ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        return [_serialize_track(r) for r in rows]


def get_track_detail(track_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        trow = conn.execute("SELECT * FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        if not trow:
            return None
        track = _serialize_track(trow)
        node_rows = conn.execute(
            "SELECT * FROM lesson_nodes WHERE track_id = ? ORDER BY order_num ASC",
            (track_id,),
        ).fetchall()
        vocab_rows = conn.execute(
            "SELECT * FROM vocabulary_cards WHERE track_id = ? ORDER BY due_at ASC, created_at DESC",
            (track_id,),
        ).fetchall()
        tutor_rows = conn.execute(
            "SELECT * FROM tutor_messages WHERE track_id = ? ORDER BY created_at ASC, rowid ASC",
            (track_id,),
        ).fetchall()
        attempt_rows = conn.execute(
            "SELECT * FROM practice_attempts WHERE track_id = ? ORDER BY created_at DESC LIMIT 25",
            (track_id,),
        ).fetchall()

        return {
            **track,
            "nodes": [_serialize_node(r) for r in node_rows],
            "vocab": [_serialize_vocab(r, track["name"], track["icon"]) for r in vocab_rows],
            "tutor_messages": [
                {
                    "id": r["id"],
                    "role": r["role"],
                    "content": r["content"],
                    "hint_chips": _safe_json_loads(r["hint_chips_json"], []),
                    "created_at": r["created_at"],
                }
                for r in tutor_rows
            ],
            "practice_attempts": [
                {
                    "id": r["id"],
                    "node_id": r["node_id"],
                    "mode": r["mode"],
                    "question": r["question"],
                    "answer": r["answer"],
                    "score": int(r["score"] or 0),
                    "xp_earned": int(r["xp_earned"] or 0),
                    "feedback": _safe_json_loads(r["feedback_json"], {}),
                    "created_at": r["created_at"],
                }
                for r in attempt_rows
            ],
        }


def create_track(
    name: str,
    level: str = "Beginner",
    native_language: str = "hi-IN",
    icon: str = "✨",
    color: str = "#4F46E5",
    description: str = "",
    nodes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    now = utc_now_iso()
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24] or "skill"
    tid = f"track_{slug}_{uuid.uuid4().hex[:5]}"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO skill_tracks
                (id, name, level, native_language, icon, color, description, xp, total_nodes, completed_nodes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?)
            """,
            (tid, name.strip(), level, native_language, icon, color, description.strip(), now, now),
        )
        _index_fts(conn, "track", tid, tid, name.strip(), name.strip(), f"{level} {description}")
        if nodes:
            for idx, item in enumerate(nodes, start=1):
                nid = new_id("node")
                status = "active"
                conn.execute(
                    """
                    INSERT INTO lesson_nodes
                        (id, track_id, order_num, title, minutes, goal, key_phrase, status, lesson_json, completed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', NULL)
                    """,
                    (
                        nid, tid, idx,
                        str(item.get("title") or f"Step {idx}").strip(),
                        int(item.get("minutes") or 5),
                        str(item.get("goal") or "").strip(),
                        str(item.get("key_phrase") or name).strip(),
                        status,
                    ),
                )
                _index_fts(conn, "lesson", nid, tid, name.strip(), str(item.get("title") or f"Step {idx}"), f"{item.get('goal', '')} {item.get('key_phrase', '')}")
        # Seed a welcoming Socratic opening message
        mid = new_id("msg")
        welcome = f"Welcome to {name.strip()}! Pick your first stepping stone and ask me anything — I'll guide you with playful hints instead of spoilers."
        conn.execute(
            """
            INSERT INTO tutor_messages (id, track_id, role, content, hint_chips_json, created_at)
            VALUES (?, ?, 'assistant', ?, ?, ?)
            """,
            (mid, tid, welcome, json.dumps(["Give me a tiny hint", "Show an analogy", "Quiz me gently"]), now),
        )
        _recalc_track_counts(conn, tid)
    return get_track_detail(tid) or {}


def update_track(track_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {"name", "level", "native_language", "icon", "color", "description"}
    updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not updates:
        return get_track_detail(track_id)
    with get_conn() as conn:
        exists = conn.execute("SELECT * FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        if not exists:
            return None
        sets = ", ".join(f"{k} = ?" for k in updates) + ", updated_at = ?"
        conn.execute(
            f"UPDATE skill_tracks SET {sets} WHERE id = ?",
            [*updates.values(), utc_now_iso(), track_id],
        )
        refreshed = conn.execute("SELECT * FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        _index_fts(conn, "track", track_id, track_id, refreshed["name"], refreshed["name"], f"{refreshed['level']} {refreshed['description']}")
    return get_track_detail(track_id)


def delete_track(track_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM academy_fts WHERE track_id = ?", (track_id,))
        conn.execute("DELETE FROM skill_tracks WHERE id = ?", (track_id,))
        return True


def replace_roadmap_nodes(track_id: str, nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        trow = conn.execute("SELECT name FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        if not trow:
            return []
        old_nodes = conn.execute("SELECT id FROM lesson_nodes WHERE track_id = ?", (track_id,)).fetchall()
        for r in old_nodes:
            _delete_fts(conn, "lesson", r["id"])
        conn.execute("DELETE FROM lesson_nodes WHERE track_id = ?", (track_id,))
        created: List[Dict[str, Any]] = []
        for idx, item in enumerate(nodes, start=1):
            nid = new_id("node")
            status = "active"
            title = str(item.get("title") or f"Step {idx}").strip()
            mins = max(3, min(15, int(item.get("minutes") or 5)))
            goal = str(item.get("goal") or "").strip()
            kp = str(item.get("key_phrase") or "").strip()
            conn.execute(
                """
                INSERT INTO lesson_nodes
                    (id, track_id, order_num, title, minutes, goal, key_phrase, status, lesson_json, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', NULL)
                """,
                (nid, track_id, idx, title, mins, goal, kp, status),
            )
            _index_fts(conn, "lesson", nid, track_id, trow["name"], title, f"{goal} {kp}")
            created.append({
                "id": nid, "track_id": track_id, "order_num": idx,
                "title": title, "minutes": mins, "goal": goal,
                "key_phrase": kp, "status": status, "lesson": {}, "completed_at": None,
            })
        _recalc_track_counts(conn, track_id)
        return created


def save_node_lesson(node_id: str, lesson: Dict[str, Any]) -> None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT ln.id, ln.track_id, ln.title, ln.goal, ln.key_phrase, st.name AS track_name
            FROM lesson_nodes ln JOIN skill_tracks st ON st.id = ln.track_id
            WHERE ln.id = ?
            """,
            (node_id,),
        ).fetchone()
        if not row:
            return
        conn.execute(
            "UPDATE lesson_nodes SET lesson_json = ? WHERE id = ?",
            (json.dumps(lesson, ensure_ascii=False), node_id),
        )
        content = " ".join([
            row["goal"] or "", row["key_phrase"] or "",
            str(lesson.get("hook", "")), str(lesson.get("explanation", "")),
            str(lesson.get("analogy", "")), str(lesson.get("example", "")),
        ])
        _index_fts(conn, "lesson", node_id, row["track_id"], row["track_name"], row["title"], content)


def complete_lesson_node(track_id: str, node_id: str, bonus_xp: int = 35) -> Dict[str, Any]:
    now = utc_now_iso()
    awarded = 0
    unlocked_next: Optional[str] = None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM lesson_nodes WHERE id = ? AND track_id = ?",
            (node_id, track_id),
        ).fetchone()
        if not row:
            return {"ok": False, "awarded_xp": 0}
        if row["status"] != "completed":
            conn.execute(
                "UPDATE lesson_nodes SET status = 'completed', completed_at = ? WHERE id = ?",
                (now, node_id),
            )
            awarded = max(0, int(bonus_xp))
            conn.execute(
                "UPDATE skill_tracks SET xp = xp + ?, updated_at = ? WHERE id = ?",
                (awarded, now, track_id),
            )
            conn.execute(
                """
                INSERT INTO study_logs (id, track_id, minutes, xp, study_date, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (new_id("log"), track_id, int(row["minutes"] or 5), awarded, today_str(), f"Completed: {row['title']}", now),
            )
        nxt = conn.execute(
            """
            SELECT id, status FROM lesson_nodes
            WHERE track_id = ? AND order_num > ?
            ORDER BY order_num ASC LIMIT 1
            """,
            (track_id, int(row["order_num"])),
        ).fetchone()
        if nxt and nxt["status"] == "locked":
            conn.execute("UPDATE lesson_nodes SET status = 'active' WHERE id = ?", (nxt["id"],))
            unlocked_next = nxt["id"]
        _recalc_track_counts(conn, track_id)
    return {"ok": True, "awarded_xp": awarded, "unlocked_node_id": unlocked_next}


# ── SM-2 Vocabulary Deck ───────────────────────────────────────────────────────

def list_vocab(track_id: Optional[str] = None, due_only: bool = False) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        params: List[Any] = []
        where: List[str] = []
        if track_id:
            where.append("vc.track_id = ?")
            params.append(track_id)
        if due_only:
            where.append("substr(vc.due_at, 1, 10) <= ?")
            params.append(today_str())
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        rows = conn.execute(
            f"""
            SELECT vc.*, st.name AS track_name, st.icon AS track_icon
            FROM vocabulary_cards vc
            JOIN skill_tracks st ON st.id = vc.track_id
            {clause}
            ORDER BY vc.due_at ASC, vc.created_at DESC
            """,
            params,
        ).fetchall()
        return [_serialize_vocab(r) for r in rows]


def add_vocab_card(
    track_id: str,
    term: str,
    meaning: str,
    transliteration: str = "",
    native_script: str = "",
    example_usage: str = "",
) -> Optional[Dict[str, Any]]:
    now = utc_now_iso()
    with get_conn() as conn:
        trow = conn.execute("SELECT id, name, icon FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        if not trow:
            return None
        # Avoid duplicate term in same track (update instead)
        existing = conn.execute(
            "SELECT * FROM vocabulary_cards WHERE track_id = ? AND lower(term) = lower(?)",
            (track_id, term.strip()),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE vocabulary_cards
                SET meaning = ?, transliteration = COALESCE(NULLIF(?, ''), transliteration),
                    native_script = COALESCE(NULLIF(?, ''), native_script),
                    example_usage = COALESCE(NULLIF(?, ''), example_usage)
                WHERE id = ?
                """,
                (meaning.strip(), transliteration.strip(), native_script.strip(), example_usage.strip(), existing["id"]),
            )
            row = conn.execute("SELECT * FROM vocabulary_cards WHERE id = ?", (existing["id"],)).fetchone()
            _index_fts(conn, "vocab", existing["id"], track_id, trow["name"], term.strip(), f"{meaning} {transliteration} {native_script}")
            return _serialize_vocab(row, trow["name"], trow["icon"])

        vid = new_id("voc")
        conn.execute(
            """
            INSERT INTO vocabulary_cards
                (id, track_id, term, meaning, transliteration, native_script, example_usage,
                 ease, interval_days, repetitions, lapses, due_at, last_reviewed_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 2.5, 0, 0, 0, ?, NULL, ?)
            """,
            (vid, track_id, term.strip(), meaning.strip(), transliteration.strip(), native_script.strip(), example_usage.strip(), now, now),
        )
        _index_fts(conn, "vocab", vid, track_id, trow["name"], term.strip(), f"{meaning} {transliteration} {native_script} {example_usage}")
        row = conn.execute("SELECT * FROM vocabulary_cards WHERE id = ?", (vid,)).fetchone()
        return _serialize_vocab(row, trow["name"], trow["icon"])


def review_vocab_card(card_id: str, quality: int) -> Optional[Dict[str, Any]]:
    """SM-2 scheduling. quality: 1=Again, 2=Hard, 3=Good, 4=Easy (also accepts 0-5)."""
    q_map = {1: 1, 2: 3, 3: 4, 4: 5}
    q = q_map.get(quality, max(0, min(5, int(quality))))
    now = utc_now_iso()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT vc.*, st.name AS track_name, st.icon AS track_icon
            FROM vocabulary_cards vc JOIN skill_tracks st ON st.id = vc.track_id
            WHERE vc.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not row:
            return None
        ease = float(row["ease"] or 2.5)
        interval = int(row["interval_days"] or 0)
        reps = int(row["repetitions"] or 0)
        lapses = int(row["lapses"] or 0)

        if q < 3:
            reps = 0
            interval = 1
            lapses += 1
        else:
            if reps == 0:
                interval = 1 if q < 5 else 3
            elif reps == 1:
                interval = 4 if q == 3 else (6 if q == 4 else 8)
            else:
                factor = 0.85 if q == 3 else (1.0 if q == 4 else 1.3)
                interval = max(2, int(round(interval * ease * factor)))
            reps += 1

        ease = max(1.3, round(ease + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)), 2))
        due_at = (datetime.now().date() + timedelta(days=interval)).isoformat() + "T00:00:00+00:00"
        xp_gain = 10 if q >= 3 else 4

        conn.execute(
            """
            UPDATE vocabulary_cards
            SET ease = ?, interval_days = ?, repetitions = ?, lapses = ?, due_at = ?, last_reviewed_at = ?
            WHERE id = ?
            """,
            (ease, interval, reps, lapses, due_at, now, card_id),
        )
        conn.execute(
            "UPDATE skill_tracks SET xp = xp + ?, updated_at = ? WHERE id = ?",
            (xp_gain, now, row["track_id"]),
        )
        conn.execute(
            """
            INSERT INTO study_logs (id, track_id, minutes, xp, study_date, note, created_at)
            VALUES (?, ?, 2, ?, ?, ?, ?)
            """,
            (new_id("log"), row["track_id"], xp_gain, today_str(), f"Reviewed card: {row['term']}", now),
        )
        updated = conn.execute(
            """
            SELECT vc.*, st.name AS track_name, st.icon AS track_icon
            FROM vocabulary_cards vc JOIN skill_tracks st ON st.id = vc.track_id
            WHERE vc.id = ?
            """,
            (card_id,),
        ).fetchone()
        return {"card": _serialize_vocab(updated), "xp_earned": xp_gain, "next_interval_days": interval}


def delete_vocab_card(card_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM vocabulary_cards WHERE id = ?", (card_id,)).fetchone()
        if not row:
            return False
        _delete_fts(conn, "vocab", card_id)
        conn.execute("DELETE FROM vocabulary_cards WHERE id = ?", (card_id,))
        return True


# ── Tutor Persistence ──────────────────────────────────────────────────────────

def add_tutor_message(
    track_id: str,
    role: str,
    content: str,
    hint_chips: Optional[List[str]] = None,
) -> Dict[str, Any]:
    now = utc_now_iso()
    mid = new_id("msg")
    chips = hint_chips or []
    with get_conn() as conn:
        trow = conn.execute("SELECT name FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        tname = trow["name"] if trow else "Skill"
        conn.execute(
            """
            INSERT INTO tutor_messages (id, track_id, role, content, hint_chips_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (mid, track_id, role, content.strip(), json.dumps(chips, ensure_ascii=False), now),
        )
        _index_fts(conn, "tutor", mid, track_id, tname, f"Tutor ({role})", content.strip())
    return {"id": mid, "track_id": track_id, "role": role, "content": content.strip(), "hint_chips": chips, "created_at": now}


def get_tutor_history(track_id: str, limit: int = 16) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, role, content, hint_chips_json, created_at
            FROM tutor_messages WHERE track_id = ?
            ORDER BY created_at DESC, rowid DESC LIMIT ?
            """,
            (track_id, limit),
        ).fetchall()
        out = [
            {
                "id": r["id"], "role": r["role"], "content": r["content"],
                "hint_chips": _safe_json_loads(r["hint_chips_json"], []), "created_at": r["created_at"],
            }
            for r in reversed(rows)
        ]
        return out


def clear_tutor_messages(track_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM academy_fts WHERE entity_type = 'tutor' AND track_id = ?", (track_id,))
        conn.execute("DELETE FROM tutor_messages WHERE track_id = ?", (track_id,))


# ── Practice Attempts & Study Logs ─────────────────────────────────────────────

def record_practice_attempt(
    track_id: str,
    node_id: Optional[str],
    mode: str,
    question: str,
    answer: str,
    score: int,
    xp_earned: int,
    feedback: Dict[str, Any],
) -> Dict[str, Any]:
    now = utc_now_iso()
    aid = new_id("att")
    mode = mode if mode in ("text", "voice", "feynman") else "text"
    with get_conn() as conn:
        trow = conn.execute("SELECT id FROM skill_tracks WHERE id = ?", (track_id,)).fetchone()
        if trow:
            conn.execute(
                """
                INSERT INTO practice_attempts
                    (id, track_id, node_id, mode, question, answer, score, xp_earned, feedback_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, track_id, node_id or None, mode, question, answer, int(score), int(xp_earned), json.dumps(feedback, ensure_ascii=False), now),
            )
            conn.execute(
                "UPDATE skill_tracks SET xp = xp + ?, updated_at = ? WHERE id = ?",
                (max(0, int(xp_earned)), now, track_id),
            )
            conn.execute(
                """
                INSERT INTO study_logs (id, track_id, minutes, xp, study_date, note, created_at)
                VALUES (?, ?, 4, ?, ?, ?, ?)
                """,
                (new_id("log"), track_id, max(0, int(xp_earned)), today_str(), f"Practice ({mode}): {score}/100", now),
            )
    return {
        "id": aid, "track_id": track_id, "node_id": node_id, "mode": mode,
        "question": question, "answer": answer, "score": int(score),
        "xp_earned": int(xp_earned), "feedback": feedback, "created_at": now,
    }


def log_study_session(track_id: Optional[str], minutes: int, xp: int, note: str = "") -> Dict[str, Any]:
    now = utc_now_iso()
    lid = new_id("log")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO study_logs (id, track_id, minutes, xp, study_date, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (lid, track_id or None, max(1, int(minutes)), max(0, int(xp)), today_str(), note.strip(), now),
        )
        if track_id and xp > 0:
            conn.execute("UPDATE skill_tracks SET xp = xp + ?, updated_at = ? WHERE id = ?", (int(xp), now, track_id))
    return {"id": lid, "track_id": track_id, "minutes": minutes, "xp": xp, "study_date": today_str()}


# ── Audio Cache (SHA-256 lang|speaker|text) ────────────────────────────────────

def get_cached_audio(language_code: str, speaker: str, text: str) -> Optional[str]:
    key = audio_cache_key(language_code, speaker, text)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT audio_base64 FROM audio_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
        return row["audio_base64"] if row else None


def put_cached_audio(language_code: str, speaker: str, text: str, audio_base64: str) -> None:
    key = audio_cache_key(language_code, speaker, text)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO audio_cache (id, cache_key, language_code, speaker, audio_base64, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (new_id("aud"), key, language_code, speaker.lower(), audio_base64, utc_now_iso()),
        )


# ── FTS5 Search ────────────────────────────────────────────────────────────────

def search_academy(query: str, limit: int = 20) -> List[Dict[str, Any]]:
    raw = (query or "").strip()
    if not raw:
        return []
    tokens = [re.sub(r"[^\w\u0900-\u0DFF]+", "", t, flags=re.UNICODE) for t in raw.split()]
    tokens = [t for t in tokens if t]
    if not tokens:
        return []
    fts_expr = " OR ".join(f'"{t}"*' for t in tokens[:6])
    with get_conn() as conn:
        try:
            rows = conn.execute(
                """
                SELECT entity_type, entity_id, track_id, track_name, title,
                       snippet(academy_fts, 5, '<mark>', '</mark>', '…', 18) AS snippet,
                       content, bm25(academy_fts) AS rank
                FROM academy_fts
                WHERE academy_fts MATCH ?
                ORDER BY rank LIMIT ?
                """,
                (fts_expr, limit),
            ).fetchall()
            if rows:
                return [
                    {
                        "entity_type": r["entity_type"],
                        "entity_id": r["entity_id"],
                        "track_id": r["track_id"],
                        "track_name": r["track_name"],
                        "title": r["title"],
                        "snippet": r["snippet"] or (r["content"] or "")[:160],
                        "content": (r["content"] or "")[:400],
                    }
                    for r in rows
                ]
        except sqlite3.OperationalError:
            pass

        like = f"%{raw}%"
        rows = conn.execute(
            """
            SELECT entity_type, entity_id, track_id, track_name, title, content
            FROM academy_fts
            WHERE title LIKE ? OR content LIKE ? OR track_name LIKE ?
            LIMIT ?
            """,
            (like, like, like, limit),
        ).fetchall()
        return [
            {
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "track_id": r["track_id"],
                "track_name": r["track_name"],
                "title": r["title"],
                "snippet": (r["content"] or "")[:160],
                "content": (r["content"] or "")[:400],
            }
            for r in rows
        ]


# ── Analytics (16-week heatmap + XP curve + mastery rings) ─────────────────────

def get_analytics() -> Dict[str, Any]:
    with get_conn() as conn:
        today = datetime.now().date()
        start_date = today - timedelta(days=111)  # 16 weeks = 112 days
        rows = conn.execute(
            """
            SELECT study_date, SUM(minutes) AS mins, SUM(xp) AS xp
            FROM study_logs
            WHERE study_date >= ?
            GROUP BY study_date
            """,
            (start_date.isoformat(),),
        ).fetchall()
        by_date = {r["study_date"]: {"minutes": int(r["mins"] or 0), "xp": int(r["xp"] or 0)} for r in rows}

        heatmap = []
        for offset in range(112):
            d = (start_date + timedelta(days=offset)).isoformat()
            info = by_date.get(d, {"minutes": 0, "xp": 0})
            xp = info["xp"]
            level = 0 if xp == 0 else (1 if xp < 35 else (2 if xp < 60 else (3 if xp < 85 else 4)))
            heatmap.append({"date": d, "minutes": info["minutes"], "xp": xp, "level": level})

        # 30-day cumulative XP series for progression SVG chart
        xp_rows = conn.execute(
            """
            SELECT study_date, SUM(xp) AS xp
            FROM study_logs
            GROUP BY study_date
            ORDER BY study_date ASC
            """
        ).fetchall()
        prior_xp = 0
        cutoff_30 = (today - timedelta(days=29)).isoformat()
        daily_map: Dict[str, int] = {}
        for r in xp_rows:
            if r["study_date"] < cutoff_30:
                prior_xp += int(r["xp"] or 0)
            else:
                daily_map[r["study_date"]] = int(r["xp"] or 0)

        xp_curve = []
        running = prior_xp
        for offset in range(30):
            d = (today - timedelta(days=29 - offset)).isoformat()
            day_xp = daily_map.get(d, 0)
            running += day_xp
            xp_curve.append({"date": d, "daily_xp": day_xp, "cumulative_xp": running})

        tracks = [_serialize_track(r) for r in conn.execute("SELECT * FROM skill_tracks ORDER BY xp DESC").fetchall()]
        total_xp = sum(t["xp"] for t in tracks)
        total_minutes = conn.execute("SELECT COALESCE(SUM(minutes), 0) FROM study_logs").fetchone()[0]
        avg_score = conn.execute("SELECT COALESCE(AVG(score), 0) FROM practice_attempts").fetchone()[0]
        total_attempts = conn.execute("SELECT COUNT(*) FROM practice_attempts").fetchone()[0]
        audio_cached = conn.execute("SELECT COUNT(*) FROM audio_cache").fetchone()[0]
        vocab_total = conn.execute("SELECT COUNT(*) FROM vocabulary_cards").fetchone()[0]
        vocab_mastered = conn.execute("SELECT COUNT(*) FROM vocabulary_cards WHERE repetitions >= 2").fetchone()[0]

        recent_attempts = conn.execute(
            """
            SELECT pa.*, st.name AS track_name, st.icon AS track_icon, st.color AS track_color
            FROM practice_attempts pa
            JOIN skill_tracks st ON st.id = pa.track_id
            ORDER BY pa.created_at DESC LIMIT 12
            """
        ).fetchall()

        return {
            "summary": {
                "total_xp": total_xp,
                "level": (total_xp // 200) + 1,
                "streak": _compute_streak(conn),
                "total_minutes": int(total_minutes or 0),
                "avg_score": round(float(avg_score or 0)),
                "total_attempts": int(total_attempts or 0),
                "audio_cached": int(audio_cached or 0),
                "vocab_total": int(vocab_total or 0),
                "vocab_mastered": int(vocab_mastered or 0),
            },
            "heatmap": heatmap,
            "xp_curve": xp_curve,
            "skill_rings": [
                {
                    "id": t["id"], "name": t["name"], "icon": t["icon"],
                    "color": t["color"], "xp": t["xp"],
                    "completed_nodes": t["completed_nodes"], "total_nodes": t["total_nodes"],
                    "mastery_pct": t["mastery_pct"],
                }
                for t in tracks
            ],
            "recent_attempts": [
                {
                    "id": r["id"], "track_id": r["track_id"],
                    "track_name": r["track_name"], "track_icon": r["track_icon"],
                    "track_color": r["track_color"], "mode": r["mode"],
                    "question": r["question"], "answer": r["answer"],
                    "score": int(r["score"] or 0), "xp_earned": int(r["xp_earned"] or 0),
                    "created_at": r["created_at"],
                }
                for r in recent_attempts
            ],
        }


# ── Exports (.md Handbook & Anki CSV) ──────────────────────────────────────────

def export_track_markdown(track_id: str) -> Optional[str]:
    detail = get_track_detail(track_id)
    if not detail:
        return None
    lines = [
        "---",
        f'title: "{detail["name"]} — GuruMantra Study Handbook"',
        f'level: "{detail["level"]}"',
        f'language: "{detail["native_language"]}"',
        f'xp: {detail["xp"]}',
        f'progress: "{detail["completed_nodes"]}/{detail["total_nodes"]}"',
        f'exported_at: "{utc_now_iso()}"',
        "---",
        "",
        f"# {detail['icon']} {detail['name']} Study Handbook",
        "",
        f"> {detail['description'] or 'Personal micro-learning roadmap generated by GuruMantra Studio v2.'}",
        "",
        f"- **Level:** {detail['level']}",
        f"- **XP Earned:** {detail['xp']} XP",
        f"- **Progress:** {detail['completed_nodes']} / {detail['total_nodes']} stepping stones ({detail['mastery_pct']}%)",
        "",
        "## Stepping-Stone Roadmap & Micro-Lessons",
        "",
    ]
    for n in detail["nodes"]:
        badge = "[DONE]" if n["status"] == "completed" else "[ACTIVE]"
        lines.append(f"### {badge} Stop {n['order_num']}: {n['title']} (~{n['minutes']} min)")
        lines.append(f"**Goal:** {n['goal']}  ")
        lines.append(f"**Say aloud:** `{n['key_phrase']}`")
        les = n.get("lesson") or {}
        if les.get("hook"):
            lines.append(f"\n> **Hook:** {les['hook']}\n")
        if les.get("explanation"):
            lines.append(les["explanation"])
        if les.get("analogy"):
            lines.append(f"\n- **Everyday Analogy:** {les['analogy']}")
        if les.get("example"):
            lines.append(f"\n```text\n{les['example']}\n```")
        if les.get("drill_question"):
            lines.append(f"\n**Active Recall Drill:** {les['drill_question']}")
        lines.append("")

    if detail["vocab"]:
        lines.extend([
            "## Bilingual Vocabulary Deck (SM-2)",
            "",
            "| Term | Meaning | Native Script | Roman Guide | Interval |",
            "| --- | --- | --- | --- | --- |",
        ])
        for v in detail["vocab"]:
            lines.append(
                f"| {v['term']} | {v['meaning']} | {v['native_script'] or '-'} | {v['transliteration'] or '-'} | {v['interval_days']}d |"
            )
        lines.append("")

    if detail["practice_attempts"]:
        lines.extend(["## Recent Practice History", ""])
        for a in detail["practice_attempts"][:10]:
            lines.append(f"- **[{a['mode'].upper()} · {a['score']}/100 · +{a['xp_earned']} XP]** {a['question']} → _{a['answer'][:140]}_")
        lines.append("")

    return "\n".join(lines)


def export_track_anki_csv(track_id: str) -> Optional[str]:
    detail = get_track_detail(track_id)
    if not detail:
        return None
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Front", "Back", "Transliteration", "NativeScript", "Example", "Tags"])
    slug = re.sub(r"[^a-z0-9]+", "_", detail["name"].lower()).strip("_")
    for v in detail["vocab"]:
        writer.writerow([
            v["term"],
            v["meaning"],
            v["transliteration"],
            v["native_script"],
            v["example_usage"],
            f"gurumantra {slug}",
        ])
    return buf.getvalue()

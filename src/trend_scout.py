"""Fetches trends (Google RSS + Reddit JSON) and asks Gemini for original drama ideas
with concrete 3-line scripts. Falls back gracefully if APIs are absent."""
import os, json, re
from xml.etree import ElementTree as ET
import requests

REDDIT_SUBS = ["AmItheAsshole", "nosleep", "TrueOffMyChest"]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"


def fetch_google_trends():
    try:
        r = requests.get("https://trends.google.com/trending/rss?geo=US", timeout=15)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        titles = [it.findtext("title", "").strip() for it in root.iter("item")]
        return [t for t in titles if t][:15]
    except Exception as e:
        print(f"[trends] err: {e}")
        return []


def fetch_reddit():
    items = []
    for sub in REDDIT_SUBS:
        try:
            r = requests.get(
                f"https://www.reddit.com/r/{sub}/hot.json?limit=10",
                headers={"User-Agent": "ai-drama-pipeline/1.0"},
                timeout=15,
            )
            r.raise_for_status()
            data = r.json()
            for c in data.get("data", {}).get("children", []):
                d = c.get("data", {})
                items.append({
                    "sub": sub,
                    "title": d.get("title", ""),
                    "score": d.get("score", 0),
                })
        except Exception as e:
            print(f"[reddit/{sub}] err: {e}")
    items.sort(key=lambda x: x["score"], reverse=True)
    return items[:15]


def call_gemini(prompt: str):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    try:
        r = requests.post(
            f"{GEMINI_URL}?key={key}",
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print(f"[gemini] err: {e}")
        return None


def _strip_fences(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text, flags=re.MULTILINE).strip()
    text = re.sub(r"```$", "", text, flags=re.MULTILINE).strip()
    return text


def fallback_ideas(n: int, categories):
    pool = [
        {
            "premise": "A bride discovers her fiancé's hidden second family the night before the wedding.",
            "hook": "The night before my wedding, I found a second phone.",
            "category": "Confession Drama",
            "script_3_lines": [
                "I found a phone hidden in his suitcase.",
                "It was full of photos of a woman and two kids.",
                "The woman? His actual wife of five years.",
            ],
            "visual_keywords": ["wedding", "phone", "rain"],
            "is_trend_based": False,
        },
        {
            "premise": "A janitor at a tech giant overhears a layoff plan and must decide who to warn.",
            "hook": "I clean toilets at a billion-dollar company. Today I heard everything.",
            "category": "Workplace Revenge",
            "script_3_lines": [
                "I was emptying bins on floor 40.",
                "The board was planning 2,000 layoffs.",
                "My sister's name was on the list.",
            ],
            "visual_keywords": ["office", "night", "cleaning"],
            "is_trend_based": False,
        },
        {
            "premise": "A traveler finds a hotel guestbook where every guest wrote their cause of death.",
            "hook": "This hotel guestbook only had one column. Cause of death.",
            "category": "Mystery/Cliffhanger",
            "script_3_lines": [
                "The sign-in sheet had only one column: cause of death.",
                "Every guest who checked in after me was dead within a week.",
                "I checked the page from three days ago. My name was there.",
            ],
            "visual_keywords": ["hotel", "book", "fog"],
            "is_trend_based": False,
        },
    ]
    return [dict(pool[i % len(pool)]) for i in range(n)]


def generate_ideas(n: int, categories=None, past_premises=None):
    trends = fetch_google_trends()
    reddit = fetch_reddit()
    past_premises = past_premises or []

    trend_blob = json.dumps({
        "google_trends": trends[:8],
        "reddit_titles": [r["title"] for r in reddit[:10]],
    }, ensure_ascii=False)

    cat_str = ", ".join(categories or [
        "Confession Drama", "Mystery/Cliffhanger", "Workplace Revenge",
        "Plot-Twist Micro-Fiction", "Moral Dilemma", "Trend-Jacking Fiction",
    ])

    prompt = f"""You write short-form drama scripts for YouTube Shorts and TikTok.

LIVE TRENDS (use only as inspiration — do NOT repeat real people's stories):
{trend_blob}

DO NOT reuse any of these previously used premises:
{json.dumps(past_premises[-30:])}

Generate {n} ORIGINAL fictional drama ideas. Each item is a JSON object:
  - "premise": one sentence; must be clearly novel
  - "hook": first sentence of script, <= 12 words, high curiosity, no clickbait
  - "category": one from: {cat_str}
  - "script_3_lines": exactly 3 short lines, each <= 18 words
  - "visual_keywords": 3-5 single-word lowercase keywords for stock B-roll
  - "is_trend_based": true if it references a live trend, else false

Return ONLY a JSON array. No prose. No markdown fences."""

    text = call_gemini(prompt)
    if text:
        try:
            ideas = json.loads(_strip_fences(text))
            if isinstance(ideas, list) and ideas:
                normalized = []
                for idea in ideas:
                    if not isinstance(idea, dict):
                        continue
                    premise = str(idea.get("premise") or "").strip()
                    hook = str(idea.get("hook") or "").strip()
                    lines = [str(line).strip() for line in idea.get("script_3_lines", []) if str(line).strip()]
                    keywords = [str(word).lower().strip() for word in idea.get("visual_keywords", []) if str(word).strip()]
                    if not premise or not hook or len(lines) != 3:
                        continue
                    normalized.append({
                        "premise": premise,
                        "hook": hook[:95],
                        "category": str(idea.get("category") or "Confession Drama"),
                        "script_3_lines": lines[:3],
                        "visual_keywords": (keywords or ["drama", "cinematic"])[:5],
                        "is_trend_based": bool(idea.get("is_trend_based", False)),
                    })
                if normalized:
                    return normalized[:n]
        except Exception as e:
            print(f"[gemini parse] {e}")

    return fallback_ideas(n, categories)
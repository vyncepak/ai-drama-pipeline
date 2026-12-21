"""Fetches separate YouTube & TikTok metrics, updates docs/stats.json,
and rewrites recommended_hours via an Epsilon-Greedy Multi-Armed Bandit
(80% exploitation of top-3 historical hours, 20% exploration of untested hours)."""
import os, json, random
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
STATS_PATH = ROOT / "docs" / "stats.json"
HISTORY_PATH = ROOT / "data" / "history.json"


def _youtube_access_token() -> str:
    secret_json = os.environ.get("YOUTUBE_CLIENT_SECRET_JSON", "")
    if not secret_json:
        return ""
    install = json.loads(secret_json)
    info = install.get("installed") or install.get("web") or install
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": info["client_id"],
        "client_secret": info["client_secret"],
        "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def _youtube_stats(video_id: str, token: str):
    r = requests.get(
        "https://www.googleapis.com/youtube/v3/videos",
        params={"part": "statistics", "id": video_id},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if r.status_code != 200:
        return None
    items = r.json().get("items", [])
    if not items:
        return None
    st = items[0].get("statistics", {})
    return {
        "views": int(st.get("viewCount", 0)),
        "likes": int(st.get("likeCount", 0)),
        "comments": int(st.get("commentCount", 0)),
    }


def _tiktok_stats(video_id: str, access_token: str):
    r = requests.post(
        "https://open.tiktokapis.com/v2/video/query/",
        params={"fields": "id,like_count,comment_count,share_count,view_count"},
        headers={"Authorization": f"Bearer {access_token}",
                 "Content-Type": "application/json"},
        json={"filters": {"video_ids": [video_id]}},
        timeout=30,
    )
    if r.status_code != 200:
        return None
    data = r.json().get("data", {}).get("videos", [])
    if not data:
        return None
    v = data[0]
    return {
        "views": int(v.get("view_count", 0) or 0),
        "likes": int(v.get("like_count", 0) or 0),
        "comments": int(v.get("comment_count", 0) or 0),
    }


def _tiktok_access_token() -> str:
    ck, cs, rt = (os.environ.get("TIKTOK_CLIENT_KEY"),
                  os.environ.get("TIKTOK_CLIENT_SECRET"),
                  os.environ.get("TIKTOK_REFRESH_TOKEN"))
    if not (ck and cs and rt):
        return ""
    r = requests.post("https://open.tiktokapis.com/v2/oauth/token/", data={
        "client_key": ck, "client_secret": cs,
        "grant_type": "refresh_token", "refresh_token": rt,
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def _parse_timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _bandit_hours(history, daily_count: int) -> list:
    by_hour = {}
    now = datetime.now(timezone.utc)
    recent_cutoff = now - timedelta(hours=48)
    for h in history:
        posted_at = h.get("posted_at")
        if not posted_at:
            continue
        ts = _parse_timestamp(posted_at)
        if ts is None:
            continue
        hour = ts.hour
        views = (h.get("youtube_views", 0) or 0) + (h.get("tiktok_views", 0) or 0)
        if ts >= recent_cutoff:
            by_hour.setdefault(hour, []).append(views)
    scored = {hr: sum(v) / len(v) for hr, v in by_hour.items() if v}
    tested_hours = set(by_hour.keys())
    picked = []
    if random.random() < 0.8 and scored:
        top = sorted(scored.items(), key=lambda kv: kv[1], reverse=True)[:3]
        for hr, _ in top:
            if all(min(abs(hr - p), 24 - abs(hr - p)) >= 2 for p in picked):
                picked.append(hr)
    while len(picked) < daily_count:
        candidates = [h for h in range(24)
                      if h not in tested_hours and h not in picked
                      and all(min(abs(h - p), 24 - abs(h - p)) >= 2 for p in picked)]
        if not candidates:
            candidates = [h for h in range(24)
                          if h not in picked
                          and all(min(abs(h - p), 24 - abs(h - p)) >= 2 for p in picked)]
        if not candidates:
            break
        picked.append(random.choice(candidates))
    return sorted(picked[:daily_count])


def _recommend(config):
    history = json.loads(HISTORY_PATH.read_text()) if HISTORY_PATH.exists() else []
    by_cat, by_orient, by_dur = {}, {}, {}
    for h in history:
        v = (h.get("youtube_views", 0) or 0) + (h.get("tiktok_views", 0) or 0)
        if h.get("category"):
            by_cat.setdefault(h["category"], []).append(v)
        if h.get("orientation"):
            by_orient.setdefault(h["orientation"], []).append(v)
        if h.get("duration"):
            by_dur.setdefault(h["duration"], []).append(v)
    ranked = sorted(((c, sum(vs)/max(1, len(vs))) for c, vs in by_cat.items()),
                    key=lambda kv: kv[1], reverse=True)
    best_cat = ranked[0][0] if ranked else (config["active_categories"][0]
                                            if config.get("active_categories") else "Confession Drama")
    best_orient = max(by_orient, key=lambda k: sum(by_orient[k])/len(by_orient[k])) if by_orient else "portrait"
    best_dur = max(by_dur, key=lambda k: sum(by_dur[k])/len(by_dur[k])) if by_dur else "30s"
    return {"orientation": best_orient, "duration": best_dur,
            "categories": [best_cat], "daily_count": config["daily_count"]}


def main():
    config_path = ROOT / "data" / "config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    if not isinstance(config, dict):
        config = {}
    history = json.loads(HISTORY_PATH.read_text()) if HISTORY_PATH.exists() else []
    if not isinstance(history, list):
        history = []
    stats = json.loads(STATS_PATH.read_text()) if STATS_PATH.exists() else {}
    if not isinstance(stats, dict):
        stats = {}

    yt_token = tt_token = ""
    try:    yt_token = _youtube_access_token()
    except Exception as e: print(f"[yt token] {e}")
    try:    tt_token = _tiktok_access_token()
    except Exception as e: print(f"[tt token] {e}")

    yt_total = {"total_views": 0, "total_likes": 0, "total_comments": 0, "videos": 0}
    tt_total = {"total_views": 0, "total_likes": 0, "total_comments": 0, "videos": 0}
    hourly_views = {"youtube": {}, "tiktok": {}}

    for h in history:
        hour = None
        ts = _parse_timestamp(h.get("posted_at"))
        if ts is not None:
            hour = ts.hour
        if yt_token and h.get("youtube_video_id"):
            try:
                s = _youtube_stats(h["youtube_video_id"], yt_token)
                if s:
                    h["youtube_views"] = s["views"]
                    h["youtube_likes"] = s["likes"]
                    h["youtube_comments"] = s["comments"]
                    yt_total["total_views"] += s["views"]
                    yt_total["total_likes"] += s["likes"]
                    yt_total["total_comments"] += s["comments"]
                    yt_total["videos"] += 1
                    if hour is not None:
                        hourly_views["youtube"][hour] = hourly_views["youtube"].get(hour, 0) + s["views"]
            except Exception as e: print(f"[yt stats] {e}")
        if tt_token and h.get("tiktok_video_id"):
            try:
                s = _tiktok_stats(h["tiktok_video_id"], tt_token)
                if s:
                    h["tiktok_views"] = s["views"]
                    h["tiktok_likes"] = s["likes"]
                    h["tiktok_comments"] = s["comments"]
                    tt_total["total_views"] += s["views"]
                    tt_total["total_likes"] += s["likes"]
                    tt_total["total_comments"] += s["comments"]
                    tt_total["videos"] += 1
                    if hour is not None:
                        hourly_views["tiktok"][hour] = hourly_views["tiktok"].get(hour, 0) + s["views"]
            except Exception as e: print(f"[tt stats] {e}")

    HISTORY_PATH.write_text(json.dumps(history, indent=2))
    stats["youtube"] = {**yt_total, "hourly_views": hourly_views["youtube"]}
    stats["tiktok"] = {**tt_total, "hourly_views": hourly_views["tiktok"]}
    stats["recommended_hours"] = _bandit_hours(history, config["daily_count"])
    stats["recommended"] = _recommend(config)
    stats["last_updated"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    STATS_PATH.write_text(json.dumps(stats, indent=2))
    print(f"[optimizer] updated stats -> recommended_hours={stats['recommended_hours']}")


if __name__ == "__main__":
    main()
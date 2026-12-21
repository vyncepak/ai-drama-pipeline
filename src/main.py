"""Entrypoint. Reads ACTION and IDEA_ID env vars, dispatches to handlers.
   Storage hygiene: all video work happens in /tmp; .mp4 never committed."""
import os, json, shutil, tempfile, traceback, random, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import trend_scout, video_builder, uploader
from src.uniqueness_guard import UniquenessGuard

CONFIG_PATH  = ROOT / "data" / "config.json"
QUEUE_PATH   = ROOT / "data" / "queue.json"
HISTORY_PATH = ROOT / "data" / "history.json"
STATS_PATH   = ROOT / "docs" / "stats.json"
TITLE_PREFIXES = ["The truth about", "Nobody expected this:", "She said one thing:", "POV:"]


def _load(p, default):
    if not p.exists():
        return default
    try:
        value = json.loads(p.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        print(f"[storage] could not read {p}: {exc}")
        return default
    if isinstance(default, list) and not isinstance(value, list):
        print(f"[storage] invalid array format in {p}; resetting")
        return default
    if isinstance(default, dict) and not isinstance(value, dict):
        print(f"[storage] invalid object format in {p}; resetting")
        return default
    return value
def _save(p, obj):      p.write_text(json.dumps(obj, indent=2, ensure_ascii=False))
def _utcnow():          return datetime.now(timezone.utc)
def _iso_z(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _posted_today(history):
    today = _utcnow().strftime("%Y-%m-%d")
    return [h for h in history if (h.get("posted_at") or "").startswith(today)]


def _should_post_now(config, stats, history):
    if len(_posted_today(history)) >= config["daily_count"]:
        return False
    current_hour = _utcnow().hour
    recommended = stats.get("recommended_hours") or []
    if not recommended:
        return True
    if current_hour in recommended:
        return True
    if current_hour >= 22 and len(_posted_today(history)) < config["daily_count"]:
        return True
    return False


def _make_title(idea):
    hook = (idea.get("hook") or "").strip()
    if hook: return hook[:95]
    return (random.choice(TITLE_PREFIXES) + " " + (idea.get("premise") or "")[:60]).strip()


def _make_description(idea):
    body = "\n".join(idea.get("script_3_lines") or [])
    return (f"{idea.get('premise', '')}\n\n{body}\n\n"
            f"#drama #storytime #shortfilm #fiction\n"
            f"(This video was generated with AI — synthetic media.)")


def _generate_into_queue(n, config, guard):
    queue = _load(QUEUE_PATH, [])
    history = _load(HISTORY_PATH, [])
    past_premises = [h.get("premise", "") for h in history[-50:]]
    ideas = trend_scout.generate_ideas(
        n=max(n, 1), categories=config.get("active_categories"),
        past_premises=past_premises,
    )
    added = 0
    for idea in ideas:
        if added >= n: break
        if not guard.premise_ok(idea.get("premise", ""), idea.get("hook", "")):
            continue
        idea["id"] = f"idea-{_utcnow().strftime('%Y%m%d%H%M%S')}-{added}"
        idea["created_at"] = _iso_z(_utcnow())
        idea["status"] = "pending"
        queue.append(idea); added += 1
    _save(QUEUE_PATH, queue)
    print(f"[queue] added {added} ideas; total={len(queue)}")


def _render_and_upload(idea, config, guard, history, stats):
    workdir = tempfile.mkdtemp(prefix="drama_")
    out_path = os.path.join(workdir, "final.mp4")
    try:
        used = video_builder.build_video(
            idea=idea, orientation=config["orientation"],
            duration=config["duration"], guard=guard,
            workdir=workdir, out_path=out_path,
        )
        title = _make_title(idea); desc = _make_description(idea)
        yt_video_id = tt_publish_id = None

        if os.environ.get("YOUTUBE_REFRESH_TOKEN") and os.environ.get("YOUTUBE_CLIENT_SECRET_JSON"):
            try:
                yt_token = uploader._youtube_access_token()
                yt_resp = uploader.upload_youtube(
                    out_path, title, desc, idea.get("visual_keywords", []),
                    yt_token, privacy="public",
                )
                yt_video_id = yt_resp.get("id")
                print(f"[yt] uploaded {yt_video_id}")
            except Exception as e:
                print(f"[yt upload err] {e}")

        if all(os.environ.get(k) for k in
               ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REFRESH_TOKEN")):
            try:
                tt_token = uploader._tiktok_access_token()
                tt_resp = uploader.upload_tiktok(out_path, tt_token)
                tt_publish_id = tt_resp.get("publish_id")
                print(f"[tt] inbox upload {tt_publish_id}")
            except Exception as e:
                print(f"[tt upload err] {e}")

        now = _utcnow()
        record = {
            "id": idea.get("id"), "premise": idea.get("premise"),
            "hook": idea.get("hook"), "category": idea.get("category"),
            "orientation": config["orientation"], "duration": config["duration"],
            "posted_at": _iso_z(now), "posting_hour": now.hour,
            "youtube_video_id": yt_video_id, "tiktok_video_id": tt_publish_id,
            "youtube_views": 0, "tiktok_views": 0,
            "used_assets": {
                "pixabay_video_ids": used["used_pixabay_video_ids"],
                "pixabay_audio_ids": used["used_pixabay_audio_ids"],
                "pollinations_hashes": used["used_pollinations_hashes"],
                "style_combos": [used["style_combo"]],
            },
        }
        history.append(record); _save(HISTORY_PATH, history)
        print(f"[done] posted: {title}")
        return record
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def handle_run_auto():
    config = _load(CONFIG_PATH, {}); stats = _load(STATS_PATH, {})
    history = _load(HISTORY_PATH, [])
    if config.get("mode") == "manual":
        print("[manual] run_auto skipped — approve queue items first"); return
    if not _should_post_now(config, stats, history):
        print("[gate] not a posting hour (or daily cap reached)"); return
    guard = UniquenessGuard(history)
    ideas = trend_scout.generate_ideas(
        n=3, categories=config.get("active_categories"),
        past_premises=[h.get("premise", "") for h in history[-50:]],
    )
    for idea in ideas:
        if not guard.premise_ok(idea.get("premise", ""), idea.get("hook", "")):
            continue
        idea["id"] = f"idea-{_utcnow().strftime('%Y%m%d%H%M%S')}"
        try:
            _render_and_upload(idea, config, guard, history, stats); return
        except Exception as e:
            print(f"[run_auto] attempt failed: {e}"); traceback.print_exc()


def handle_generate():
    config = _load(CONFIG_PATH, {}); history = _load(HISTORY_PATH, [])
    guard = UniquenessGuard(history)
    _generate_into_queue(min(config.get("daily_count", 5), 5), config, guard)


def handle_approve(idea_id):
    if not idea_id: print("[approve] no idea_id"); return
    config = _load(CONFIG_PATH, {}); queue = _load(QUEUE_PATH, [])
    history = _load(HISTORY_PATH, []); stats = _load(STATS_PATH, {})
    guard = UniquenessGuard(history)
    target = None
    for i, idea in enumerate(queue):
        if idea.get("id") == idea_id:
            target = queue.pop(i); break
    if not target: print(f"[approve] not found: {idea_id}"); return
    try:
        _render_and_upload(target, config, guard, history, stats)
        _save(QUEUE_PATH, queue)
    except Exception as e:
        print(f"[approve] failed: {e}"); traceback.print_exc()
        target["status"] = "error"; target["error"] = str(e)
        queue.append(target); _save(QUEUE_PATH, queue)


def handle_reject(idea_id):
    if not idea_id: print("[reject] no idea_id"); return
    queue = [i for i in _load(QUEUE_PATH, []) if i.get("id") != idea_id]
    _save(QUEUE_PATH, queue)
    print(f"[reject] removed {idea_id}")


def main():
    action = os.environ.get("ACTION", "run_auto")
    idea_id = os.environ.get("IDEA_ID", "")
    print(f"[main] action={action} idea_id={idea_id}")
    try:
        if action == "run_auto":         handle_run_auto()
        elif action == "generate_ideas": handle_generate()
        elif action == "approve_id":     handle_approve(idea_id)
        elif action == "reject_id":      handle_reject(idea_id)
        else: print(f"[main] unknown action: {action}")
    except Exception as e:
        print(f"[main] fatal: {e}"); traceback.print_exc(); sys.exit(1)


if __name__ == "__main__":
    main()
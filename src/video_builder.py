"""Renders a portrait (1080x1920) or landscape (1920x1080) MP4 from an idea.
Visuals: Pollinations AI images (Ken Burns) + Pixabay stock clips (alternating).
Audio: edge-tts neural voice + Pixabay music with subtle EQ/pitch shift.
Captions: burned-in ASS subtitles, randomized font/color styles.
All temp files live in /tmp and are cleaned up by main.py."""
import os, asyncio, subprocess, hashlib, random, urllib.parse
import requests
import edge_tts

VOICES = [
    "en-US-AvaNeural", "en-US-AndrewNeural", "en-GB-SoniaNeural",
    "en-US-BrianNeural", "en-AU-NatashaNeural", "en-US-EmmaNeural",
]
RATES = ["-5%", "-2%", "0%", "+3%", "+5%", "+8%"]
CAPTION_STYLES = {
    "white_bold":     {"font": "DejaVu Sans", "size": 64, "primary": "&H00FFFFFF", "outline": "&H00000000", "border": 4},
    "yellow_outline": {"font": "DejaVu Sans", "size": 62, "primary": "&H0000FFFF", "outline": "&H00000000", "border": 5},
    "cyan_highlight": {"font": "DejaVu Sans", "size": 60, "primary": "&H00FFFF00", "outline": "&H00000000", "border": 4},
    "pink_shadow":    {"font": "DejaVu Sans", "size": 64, "primary": "&H00FF80FF", "outline": "&H00000000", "border": 4},
}
TARGET_SECS = {"15s": 15, "30s": 30, "45s": 45, "60s": 60, "3m": 180}


def _dims(orientation):
    return (1080, 1920) if orientation == "portrait" else (1920, 1080)


def _probe_duration(path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)]
    )
    return float(out.decode().strip())


def _synth_voice(text: str, voice: str, rate: str, out_mp3: str) -> None:
    async def _do():
        comm = edge_tts.Communicate(text, voice, rate=rate)
        await comm.save(out_mp3)
    asyncio.run(_do())


def _fetch_pollinations(prompt: str, w: int, h: int, seed: int, out_path: str) -> None:
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}"
    url += f"?width={w}&height={h}&seed={seed}&nologo=true&model=flux"
    headers = {}
    key = os.environ.get("POLLINATIONS_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    r = requests.get(url, headers=headers, timeout=90)
    r.raise_for_status()
    content_type = r.headers.get("Content-Type", "")
    if "image" not in content_type.lower() or len(r.content) < 100:
        raise RuntimeError("Pollinations did not return a valid image")
    with open(out_path, "wb") as f:
        f.write(r.content)


def _pixabay_videos(query: str, orientation: str, per_page: int = 20):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return []
    params = {"key": key, "q": query, "per_page": per_page,
              "video_type": "film", "safesearch": "true"}
    if orientation == "portrait":
        params["orientation"] = "vertical"
    else:
        params["orientation"] = "horizontal"
    r = requests.get("https://pixabay.com/api/videos/", params=params, timeout=20)
    r.raise_for_status()
    out = []
    for h in r.json().get("hits", []):
        v = h.get("videos", {})
        url = None
        for k in ("large", "medium", "small"):
            if k in v and v[k].get("url"):
                url = v[k]["url"]
                break
        if url:
            out.append({"id": h["id"], "url": url, "tags": h.get("tags", "")})
    return out


def _pixabay_music(query: str = "cinematic"):
    key = os.environ.get("PIXABAY_API_KEY")
    if not key:
        return []
    params = {"key": key, "q": query, "category": "music",
              "per_page": 20, "safesearch": "true"}
    r = requests.get("https://pixabay.com/api/", params=params, timeout=20)
    r.raise_for_status()
    out = []
    for h in r.json().get("hits", []):
        if h.get("audio"):
            out.append({"id": h["id"], "url": h["audio"]})
    return out


def _download(url: str, out_path: str) -> None:
    r = requests.get(url, timeout=120, stream=True)
    r.raise_for_status()
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=65536):
            f.write(chunk)


def _scene_from_image(img: str, out: str, dur: float, w: int, h: int, direction: str):
    scale = (
        f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,"
        f"crop={w*2}:{h*2}"
    )
    if direction == "zoom-in":
        zp = f"zoompan=z='min(zoom+0.0015,1.5)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={int(dur*30)}:s={w}x{h}:fps=30"
    elif direction == "zoom-out":
        zp = f"zoompan=z='max(1.5-0.0015*on,1.0)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={int(dur*30)}:s={w}x{h}:fps=30"
    elif direction == "pan-left":
        zp = f"zoompan=z=1.4:x='(iw-iw/zoom)*(on/{int(dur*30)})':y='ih/2-(ih/zoom/2)':d={int(dur*30)}:s={w}x{h}:fps=30"
    else:
        zp = f"zoompan=z=1.4:x='(iw-iw/zoom)*(1-on/{int(dur*30)})':y='ih/2-(ih/zoom/2)':d={int(dur*30)}:s={w}x{h}:fps=30"
    vf = f"{scale},{zp},format=yuv420p"
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", img, "-t", str(dur),
        "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-an", out,
    ], check=True, capture_output=True)


def _scene_from_clip(clip: str, out: str, dur: float, w: int, h: int):
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
          f"crop={w}:{h},fps=30,format=yuv420p")
    subprocess.run([
        "ffmpeg", "-y", "-stream_loop", "-1", "-i", clip, "-t", str(dur),
        "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-an", out,
    ], check=True, capture_output=True)


def _concat_videos(parts, out):
    with open(out + ".txt", "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", out + ".txt",
        "-c", "copy", out,
    ], check=True, capture_output=True)


def _concat_audio_with_pad(parts, durs, target_total, out):
    with open(out + ".txt", "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")
    if target_total > sum(durs) + 0.25:
        silence = out + "_silence.mp3"
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", str(target_total - sum(durs)), "-c:a", "libmp3lame", silence,
        ], check=True, capture_output=True)
        with open(out + ".txt", "a") as f:
            f.write(f"file '{silence}'\n")
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", out + ".txt",
        "-c:a", "libmp3lame", "-b:a", "128k", out,
    ], check=True, capture_output=True)


def _write_ass(lines, start_times, durations, style_name, w, h, out_path):
    s = CAPTION_STYLES[style_name]
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{s['font']},{s['size']},{s['primary']},{s['outline']},&H80000000,-1,0,0,0,100,100,0,0,1,{s['border']},2,2,60,60,180,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for ln, st, dur in zip(lines, start_times, durations):
        start = f"{int(st)//3600}:{(int(st)//60)%60:02d}:{st%60:05.2f}"
        end   = f"{int(st+dur)//3600}:{(int(st+dur)//60)%60:02d}:{(st+dur)%60:05.2f}"
        text = ln.replace("\n", "\\N").replace(",", "\\,")
        events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{{\\fad(200,200)}}{text}")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")


def _final_compose(silent_video, audio_path, music_path, ass_path, out_path, duration):
    sub_expr = f"ass='{ass_path}'"
    if music_path:
        fc = (
            f"[0:v]{sub_expr},format=yuv420p[v];"
            f"[1:a]volume=1.0[voice];"
            f"[2:a]volume=0.14,asetrate=44100*{random.uniform(0.985,1.015):.4f},aresample=44100,"
            f"equalizer=f=120:t=q:w=1:g=2,equalizer=f=6000:t=q:w=1:g=-1[bgm];"
            f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0[a]"
        )
        cmd = ["ffmpeg", "-y", "-i", silent_video, "-i", audio_path, "-i", music_path,
               "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
               "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", out_path]
    else:
        fc = f"[0:v]{sub_expr},format=yuv420p[v]"
        cmd = ["ffmpeg", "-y", "-i", silent_video, "-i", audio_path,
               "-filter_complex", fc, "-map", "[v]", "-map", "1:a",
               "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", out_path]
    subprocess.run(cmd, check=True, capture_output=True)


def build_video(idea, orientation, duration, guard, workdir: str, out_path: str):
    w, h = _dims(orientation)
    target = TARGET_SECS.get(duration, TARGET_SECS["30s"])
    raw_lines = idea.get("script_3_lines") or []
    lines = [str(line).strip() for line in raw_lines if str(line).strip()][:3]
    if not lines:
        lines = [str(idea.get("hook") or idea.get("premise") or "A dramatic story unfolds.")]
    keywords = idea.get("visual_keywords") or ["drama", "cinematic"]

    for _ in range(30):
        voice = random.choice(VOICES)
        rate = random.choice(RATES)
        cap = random.choice(list(CAPTION_STYLES.keys()))
        if guard.style_ok(voice, rate, cap):
            break
    used_style = f"{voice}|{rate}|{cap}"

    line_audios, line_durs = [], []
    for i, ln in enumerate(lines):
        ap = os.path.join(workdir, f"line_{i}.mp3")
        _synth_voice(ln, voice, rate, ap)
        line_durs.append(_probe_duration(ap))
        line_audios.append(ap)

    total_audio = sum(line_durs)
    if total_audio < target:
        extra = target - total_audio
        visual_durs = [d + extra / len(lines) for d in line_durs]
        padded_audio_total = target
    else:
        visual_durs = list(line_durs)
        padded_audio_total = total_audio

    full_audio = os.path.join(workdir, "full.mp3")
    _concat_audio_with_pad(line_audios, line_durs, padded_audio_total, full_audio)

    start_times, cum = [], 0.0
    for vd in visual_durs:
        start_times.append(cum)
        cum += vd

    scenes, used_video_ids, used_hashes = [], [], []
    for i, vd in enumerate(visual_durs):
        scene_path = os.path.join(workdir, f"scene_{i}.mp4")
        prefer_clip = (i % 2 == 1)
        kw = keywords[i % len(keywords)]
        built = False
        if prefer_clip:
            clips = _pixabay_videos(kw, orientation, 8)
            fresh_ids = guard.filter_video_ids([c["id"] for c in clips])
            clips_full = [c for c in clips if c["id"] in fresh_ids]
            if clips_full:
                c = random.choice(clips_full)
                clip_path = os.path.join(workdir, f"clip_{i}.mp4")
                try:
                    _download(c["url"], clip_path)
                    _scene_from_clip(clip_path, scene_path, vd, w, h)
                    used_video_ids.append(c["id"])
                    built = True
                except Exception as e:
                    print(f"[clip] fallback to image: {e}")
        if not built:
            prompt = f"{kw}, cinematic dramatic scene, {orientation}, ultra detailed, moody lighting, film grain"
            if not guard.prompt_ok(prompt):
                prompt += f", variation {random.randint(1, 99999)}"
            seed = random.randint(1, 2_000_000_000)
            img_path = os.path.join(workdir, f"img_{i}.png")
            _fetch_pollinations(prompt, w, h, seed, img_path)
            direction = random.choice(["zoom-in", "zoom-out", "pan-left", "pan-right"])
            _scene_from_image(img_path, scene_path, vd, w, h, direction)
            hsh = hashlib.sha256(prompt.strip().lower().encode()).hexdigest()[:16]
            used_hashes.append(hsh)
        scenes.append(scene_path)

    silent = os.path.join(workdir, "silent.mp4")
    _concat_videos(scenes, silent)

    ass_path = os.path.join(workdir, "subs.ass")
    _write_ass(lines, start_times, visual_durs, cap, w, h, ass_path)

    music_path, used_audio_ids = None, []
    tracks = _pixabay_music()
    fresh = guard.filter_audio_ids([t["id"] for t in tracks])
    fresh_tracks = [t for t in tracks if t["id"] in fresh]
    if fresh_tracks:
        m = random.choice(fresh_tracks)
        music_path = os.path.join(workdir, "music.mp3")
        try:
            _download(m["url"], music_path)
            used_audio_ids.append(m["id"])
        except Exception as e:
            print(f"[music] {e}")
            music_path = None

    _final_compose(silent, full_audio, music_path, ass_path, out_path, min(target, cum))

    return {
        "voice": voice, "rate": rate, "caption_style": cap,
        "used_pixabay_video_ids": used_video_ids,
        "used_pixabay_audio_ids": used_audio_ids,
        "used_pollinations_hashes": used_hashes,
        "style_combo": used_style,
    }
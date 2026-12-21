"""YouTube Data API v3 upload + TikTok Content Posting API (Inbox Upload)."""
import os, json, requests

YT_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_UPLOAD_INIT = "https://www.googleapis.com/upload/youtube/v3/videos"
TT_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TT_INBOX_INIT = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"


def _youtube_access_token() -> str:
    secret_json = os.environ.get("YOUTUBE_CLIENT_SECRET_JSON", "")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "")
    if not secret_json or not refresh_token:
        raise RuntimeError("YouTube credentials are not configured")
    try:
        install = json.loads(secret_json)
    except json.JSONDecodeError as exc:
        raise RuntimeError("YOUTUBE_CLIENT_SECRET_JSON is not valid JSON") from exc
    info = install.get("installed") or install.get("web") or install
    r = requests.post(YT_TOKEN_URL, data={
        "client_id": info["client_id"],
        "client_secret": info["client_secret"],
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def upload_youtube(video_path: str, title: str, description: str,
                   tags, access_token: str, privacy: str = "public") -> dict:
    size = os.path.getsize(video_path)
    metadata = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": [t for t in tags if isinstance(t, str)][:30],
            "categoryId": "24",
        },
        "status": {
            "privacyStatus": privacy,
            "containsSyntheticMedia": True,
            "selfDeclaredMadeForKids": False,
        },
    }
    init = requests.post(
        f"{YT_UPLOAD_INIT}?uploadType=resumable&part=snippet,status",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": "video/mp4",
        },
        json=metadata, timeout=30,
    )
    init.raise_for_status()
    location = init.headers["Location"]
    with open(video_path, "rb") as f:
        up = requests.put(
            location, data=f,
            headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
            timeout=900,
        )
    up.raise_for_status()
    return up.json()


def _tiktok_access_token() -> str:
    client_key = os.environ.get("TIKTOK_CLIENT_KEY", "")
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET", "")
    refresh_token = os.environ.get("TIKTOK_REFRESH_TOKEN", "")
    if not (client_key and client_secret and refresh_token):
        raise RuntimeError("TikTok credentials are not configured")
    r = requests.post(TT_TOKEN_URL, data={
        "client_key": client_key,
        "client_secret": client_secret,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def upload_tiktok(video_path: str, access_token: str) -> dict:
    size = os.path.getsize(video_path)
    init = requests.post(
        TT_INBOX_INIT,
        headers={"Authorization": f"Bearer {access_token}",
                 "Content-Type": "application/json"},
        json={"source_info": {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": size,
            "total_chunk_count": 1,
        }},
        timeout=30,
    )
    init.raise_for_status()
    upload_url = init.json()["data"]["upload_url"]
    with open(video_path, "rb") as f:
        up = requests.put(
            upload_url,
            headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes 0-{size-1}/{size}",
                "Content-Length": str(size),
            },
            data=f, timeout=900,
        )
    up.raise_for_status()
    return init.json()["data"]
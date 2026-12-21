"""YouTube Data API v3 upload + TikTok Content Posting API (Inbox Upload)."""
import os, json, requests

YT_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_UPLOAD_INIT = "https://www.googleapis.com/upload/youtube/v3/videos"
TT_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TT_INBOX_INIT = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"


def _youtube_access_token() -> str:
    secret_json = os.environ["YOUTUBE_CLIENT_SECRET_JSON"]
    install = json.loads(secret_json)
    info = install.get("installed") or install.get("web") or install
    r = requests.post(YT_TOKEN_URL, data={
        "client_id": info["client_id"],
        "client_secret": info["client_secret"],
        "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"],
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
    r = requests.post(TT_TOKEN_URL, data={
        "client_key": os.environ["TIKTOK_CLIENT_KEY"],
        "client_secret": os.environ["TIKTOK_CLIENT_SECRET"],
        "grant_type": "refresh_token",
        "refresh_token": os.environ["TIKTOK_REFRESH_TOKEN"],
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
import os
import time
import requests
from cachetools import TTLCache

CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "")

# 캐시: 토큰/검색/트랙디테일 (Rate Limit 대비)
_token_cache = {"token": None, "exp": 0}
search_cache = TTLCache(maxsize=512, ttl=60)      # 검색 60초 캐싱
track_cache = TTLCache(maxsize=2048, ttl=300)     # 트랙 디테일 5분 캐싱

def _require_creds():
    if not CLIENT_ID or not CLIENT_SECRET:
        raise RuntimeError("Spotify CLIENT_ID/CLIENT_SECRET이 설정되지 않았습니다. .env를 확인하세요.")

def get_app_token() -> str:
    _require_creds()
    now = int(time.time())
    if _token_cache["token"] and now < _token_cache["exp"] - 10:
        return _token_cache["token"]

    url = "https://accounts.spotify.com/api/token"
    data = {"grant_type": "client_credentials"}
    res = requests.post(url, data=data, auth=(CLIENT_ID, CLIENT_SECRET), timeout=6)
    res.raise_for_status()
    payload = res.json()
    token = payload["access_token"]
    exp = now + int(payload.get("expires_in", 3600))
    _token_cache.update({"token": token, "exp": exp})
    return token

def spotify_get(path: str, params=None):
    token = get_app_token()
    headers = {"Authorization": f"Bearer {token}"}
    url = f"https://api.spotify.com{path}"
    r = requests.get(url, headers=headers, params=params, timeout=6)
    r.raise_for_status()
    return r.json()

def search_tracks(keyword: str, limit: int = 10, offset: int = 0):
    key = (keyword.strip().lower(), offset)
    if key in search_cache:
        return search_cache[key]

    data = spotify_get(
        "/v1/search",
        params={
            "q": keyword,
            "type": "track",
            "limit": limit,
            "offset": offset
        }
    )

    search_cache[key] = data
    return data

def get_tracks_by_ids(track_ids):
    # Spotify /v1/tracks?ids= (최대 50개씩)
    ids = [tid for tid in track_ids if tid]
    result = {}
    missing = []
    for tid in ids:
        if tid in track_cache:
            result[tid] = track_cache[tid]
        else:
            missing.append(tid)

    # batch fetch
    for i in range(0, len(missing), 50):
        chunk = missing[i:i+50]
        if not chunk:
            continue
        data = spotify_get("/v1/tracks", params={"ids": ",".join(chunk)})
        tracks = data.get("tracks", []) or []
        for t in tracks:
            if t and t.get("id"):
                track_cache[t["id"]] = t
                result[t["id"]] = t

    # 입력 순서대로 반환
    return [result.get(tid) for tid in ids if result.get(tid)]

# spotify.py
# -*- coding: utf-8 -*-
import os
import time
import requests
from cachetools import TTLCache

CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "")
SPOTIFY_MARKET = os.getenv("SPOTIFY_MARKET", "KR")

# 토큰/검색/트랙 디테일 캐시
_token_cache = {"token": None, "exp": 0}
search_cache = TTLCache(maxsize=512, ttl=60)   # 검색 60초 캐싱 (offset 단위)
track_cache = TTLCache(maxsize=2048, ttl=300)  # 트랙 디테일 5분 캐싱

class RateLimitError(Exception):
    """429를 상위에서 구분 처리(알림/백오프)하기 위함."""
    def __init__(self, retry_after: str | None = None):
        super().__init__("Spotify API rate-limited")
        self.retry_after = retry_after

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
    if r.status_code == 429:
        raise RateLimitError(retry_after=r.headers.get("Retry-After"))
    r.raise_for_status()
    return r.json()

def search_tracks(keyword: str, limit: int = 10, offset: int = 0):
    """
    returns: (items: list, total: int)
    """
    if not keyword or not keyword.strip():
        return [], 0
    limit = max(1, min(int(limit), 50))  # Spotify 최대 50
    offset = max(0, int(offset))
    kw = keyword.strip()
    cache_key = (kw.lower(), limit, offset, SPOTIFY_MARKET)

    if cache_key in search_cache:
        return search_cache[cache_key]

    params = {
        "q": kw,
        "type": "track",
        "limit": limit,
        "offset": offset,
        "market": SPOTIFY_MARKET,
    }
    data = spotify_get("/v1/search", params=params)
    tracks_obj = (data.get("tracks") or {})
    items = (tracks_obj.get("items") or [])
    total = int(tracks_obj.get("total") or 0)

    result = (items, total)
    search_cache[cache_key] = result
    return result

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

    return [result.get(tid) for tid in ids if result.get(tid)]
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
search_cache = TTLCache(maxsize=512, ttl=60)      # 검색 60초 캐싱
track_cache = TTLCache(maxsize=2048, ttl=300)     # 트랙 디테일 5분 캐싱
popular_cache = TTLCache(maxsize=64, ttl=300)  # 5분 캐싱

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

    # 입력 순서대로 반환
    return [result.get(tid) for tid in ids if result.get(tid)]

def get_popular_tracks(market: str="KR",limit: int=20):
    """
    '차트/인기' 공개 플레이리스트에서 트랙을 뽑아 인기 섹션으로 제공
    - App Token만 사용
    - 5분 TTL 캐시
    """
    key = (market, int(limit))
    if key in popular_cache:
        return popular_cache[key]
    
    # 1) 차트 플레이리스트를 검색해서 하나 고른다
    #    (한국이면 'Top 50 - South Korea'가 잘 맞고, 없으면 global로 폴백)
    candidates = [
        "Today's Top Hits",
    ]
    
    playlist_id = None
    for q in candidates:
        data = spotify_get("/v1/search", params={"q": q, "type": "playlist", "limit": limit,"market":market})
        items = (data.get("playlists") or {}).get("items") or []
        for it in items:
            if not it:
                continue
            
            pid = it.get("id")
            if pid:
                playlist_id = pid
                break

        if playlist_id:
            break
    
    if not playlist_id:
        popular_cache[key] = []
        return []
    
    # 2) 그 플레이리스트의 트랙을 가져온다
    # /v1/playlists/{playlist_id}/tracks 또는 /v1/playlists/{playlist_id}/items 사용 가능
    pl = spotify_get(
        f"/v1/playlists/{playlist_id}/tracks",
        params={"limit": min(int(limit) * 2, 50), "market": market}
    )

    items = pl.get("items") or []
    tracks = []
    for it in items:
        t = (it or {}).get("track")
        if t and t.get("id"):
            tracks.append(t)

    # 3) limit만큼만
    tracks = tracks[:int(limit)]
    print("popular playlist_id:", playlist_id, "tracks:", len(tracks))
    # 4) track_cache에도 저장해두면 상세 렌더링/재사용에 도움됨
    for t in tracks:
        tid = t.get("id")
        if tid:
            track_cache[tid] = t

    popular_cache[key] = tracks
    
    return tracks

# spotify.py에 추가
def get_tracks_from_playlist_search(queries, market="KR", limit=12, cache_key_prefix="topic"):
    key = (cache_key_prefix, market, int(limit), tuple(queries))
    if key in popular_cache:
        return popular_cache[key]

    playlist_id = None
    for q in queries:
        data = spotify_get("/v1/search", params={"q": q, "type": "playlist", "limit": 10, "market": market})
        items = (data.get("playlists") or {}).get("items") or []
        for it in items:
            pid = (it or {}).get("id")
            if pid:
                playlist_id = pid
                break
        if playlist_id:
            break

    if not playlist_id:
        popular_cache[key] = []
        return []

    pl = spotify_get(
        f"/v1/playlists/{playlist_id}/tracks",
        params={"limit": min(int(limit) * 2, 50), "market": market}
    )

    items = pl.get("items") or []
    tracks = []
    seen = set()
    for it in items:
        t = (it or {}).get("track")
        if not t:
            continue
        tid = t.get("id")
        if tid and tid not in seen:
            seen.add(tid)
            tracks.append(t)

    tracks = tracks[:int(limit)]

    for t in tracks:
        tid = t.get("id")
        if tid:
            track_cache[tid] = t

    popular_cache[key] = tracks
    return tracks
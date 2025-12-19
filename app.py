import os
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, jsonify
import requests
from dotenv import load_dotenv
from db import get_db
from spotify import search_tracks, get_tracks_by_ids, get_popular_tracks,get_tracks_from_playlist_search
from auth import bp as auth_bp
from urllib.parse import urlparse, parse_qs
from math import ceil
from spotify import search_tracks, get_tracks_by_ids, RateLimitError
from time import time
from spotify import SPOTIFY_MARKET

load_dotenv()

def create_app():
    app = Flask(__name__)
    app.secret_key = os.getenv("FLASK_SECRET_KEY", "change-me")
    app.register_blueprint(auth_bp)

    def login_required():
        if not session.get("user_id"):
            flash("로그인이 필요합니다.")
            return False
        return True

    
    @app.route("/", methods=["GET", "POST"])
    def index():
        # --- 무한 스크롤 전용 파라미터/상수 ---
        API_OFFSET_LIMIT = 1000
        DEFAULT_PAGE_SIZE = 10

        # PRG: POST -> GET
        if request.method == "POST":
            keyword = (request.form.get("keyword") or "").strip()
            if not keyword:
                flash("검색어를 입력하세요.")
                return redirect(url_for("index"))
            return redirect(url_for("index", keyword=keyword, offset=0))

        # --- 입력 파라미터 ---
        keyword = (request.args.get("keyword") or "").strip()
        offset = max(0, request.args.get("offset", default=0, type=int))
        limit = request.args.get("limit", default=DEFAULT_PAGE_SIZE, type=int)
        limit = max(1, min(limit, 50))  # Spotify 최대 50
        is_ajax = (request.args.get("ajax") == "1")

        # --- 공통 응답 기본값 ---
        tracks = []
        playlists = []
        total = 0
        has_more = False
        next_offset = None
        api_capped = False
        accessible_total = 0
        
        popular_tracks = []
        sections = []
        
        try:
            popular_tracks = get_popular_tracks(market="KR",limit=20)
        except Exception as e:
            print("popular error:",e)

        # 플레이리스트 드롭다운(최초 렌더에서만 사용)
        if session.get("user_id"):
            conn = get_db()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, playlist_name FROM playlist WHERE user_id=%s ORDER BY id DESC",
                        (session["user_id"],),
                    )
                    playlists = cur.fetchall()
            finally:
                conn.close()

         # ✅ 검색어 없을 때(=메인 초기화면)만 주제/인기 로드
        if not keyword and not is_ajax:
            # (A) 주제 섹션들
            TOPICS = [
                {"slug": "trending_kr", "title": "대한민국 인기 상승 곡", "queries": ["Viral 50 - South Korea", "Viral 50"], "limit": 8},
                {"slug": "top50_kr", "title": "Top 50 - Korea", "queries": ["Top 50 - South Korea", "Top 50"], "limit": 8},
                {"slug": "today_hits", "title": "Today's Top Hits", "queries": ["Today's Top Hits"], "limit": 8},
                {"slug": "kpop", "title": "K-Pop 핫트랙", "queries": ["K-Pop ON!", "Kpop"], "limit": 8},
            ]

            for t in TOPICS:
                try:
                    items = get_tracks_from_playlist_search(
                        t["queries"], market="KR", limit=t["limit"], cache_key_prefix=t["slug"]
                    )
                except Exception as e:
                    print("topic error:", t["slug"], e)
                    items = []
                sections.append({"slug": t["slug"], "title": t["title"], "tracks": items})
                
        if keyword:
            try:
                # why: Spotify offset cap
                offset_clamped = min(offset, API_OFFSET_LIMIT)

                # 1) 검색
                tracks, observed_total = search_tracks(keyword, limit=limit, offset=offset_clamped)

                # 2) 정준 total(세션 고정, 단조 증가)
                canon_key = f"canon::{(keyword or '').strip().lower()}"
                if session.get("canon_key") != canon_key:
                    session["canon_key"] = canon_key
                    session["canon_total"] = 0
                prev_total = int(session.get("canon_total", 0) or 0)
                canon_total = max(prev_total, int(observed_total or 0))
                session["canon_total"] = canon_total
                total = canon_total

                # 3) 첫 진입(=offset 0)에서 offset=1000 프로브로 더 큰 total 확보(실패 무시)
                if offset_clamped == 0:
                    try:
                        _, t2 = search_tracks(keyword, limit=1, offset=API_OFFSET_LIMIT)
                        if t2 and t2 > total:
                            session["canon_total"] = int(t2)
                            total = int(t2)
                    except Exception:
                        pass  # why: 프로브 실패해도 UI는 계속 가야 함

                # 4) next/has_more 계산 (접근 가능 총합 상한 반영)
                accessible_total = min(int(total or 0), API_OFFSET_LIMIT + limit)
                api_capped = accessible_total < int(total or 0)

                fetched = len(tracks)
                has_more = (offset_clamped + fetched) < accessible_total and offset_clamped < API_OFFSET_LIMIT
                next_offset = (offset_clamped + fetched) if has_more else None

            except RateLimitError as rle:
                if is_ajax:
                    # why: 클라이언트가 재시도 제어
                    return jsonify({"error": "rate_limited", "retry_after": rle.retry_after or "unknown"}), 200
                flash(f"Spotify 요청이 너무 많습니다. 잠시 후 다시 시도하세요. Retry-After: {rle.retry_after or 'unknown'}초")
            except Exception:
                if is_ajax:
                    return jsonify({"error": "upstream"}), 200
                flash("Spotify API 호출에 실패했습니다. 잠시 후 다시 시도하세요.")

        # --- AJAX: JSON(무한 스크롤 추가 로드) ---
        if is_ajax:
            return jsonify({
                "items": tracks,            # Spotify 원본 JSON 덩어리 그대로
                "has_more": has_more,
                "next_offset": next_offset,
                "total": int(total or 0),
                "api_capped": api_capped,
                "accessible_total": accessible_total,
            })

        # --- 최초 렌더: 초기 배치 + 무한 스크롤 상태값 전달 ---
        return render_template(
            "index.html",
            tracks=tracks,
            keyword=keyword,
            playlists=playlists,
            total=total,
            # 무한 스크롤용 상태
            limit=limit,
            next_offset=next_offset,
            has_more=has_more,
            # (선택) 배지
            api_capped=api_capped,
            accessible_total=accessible_total,
            popular_tracks=popular_tracks,
            sections=sections
        )

    @app.route("/playlist")
    def my_playlists():
        if not login_required():
            return redirect(url_for("auth.login"))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                # 내 플레이리스트 목록 (+ username 포함)
                cur.execute(
                    """SELECT p.id, p.playlist_name, p.is_open, u.username,
                            (SELECT COUNT(*) FROM playlist_track pt WHERE pt.playlist_id=p.id) AS track_count
                        FROM playlist p
                        JOIN users u ON u.id = p.user_id
                        WHERE p.user_id=%s
                        ORDER BY p.id DESC""",
                    (session["user_id"],)
                )
                playlists = cur.fetchall()

                # 각 플레이리스트별 최근 트랙 4개 track_id 뽑기
                preview_ids_map = {}
                for p in playlists:
                    cur.execute(
                        """SELECT track_id
                            FROM playlist_track
                            WHERE playlist_id=%s
                            ORDER BY id DESC
                            LIMIT 4""",
                        (p["id"],)
                    )
                    preview_ids_map[p["id"]] = [r["track_id"] for r in cur.fetchall()]
        finally:
            conn.close()

        # --- Spotify에서 트랙 상세(앨범 이미지 포함) 가져오기: 한 번에 모아서 호출 ---
        all_ids = []
        for ids in preview_ids_map.values():
            all_ids.extend(ids)

        # 중복 제거(순서 유지)
        unique_ids = list(dict.fromkeys(all_ids))

        def chunked(lst, n):
            for i in range(0, len(lst), n):
                yield lst[i:i+n]

        track_map = {}
        if unique_ids:
            try:
                # Spotify tracks API는 보통 50개 제한이어서 안전하게 청크 호출
                for chunk in chunked(unique_ids, 50):
                    spotify_tracks = get_tracks_by_ids(chunk)
                    for t in (spotify_tracks or []):
                        if t and t.get("id"):
                            track_map[t["id"]] = t
            except Exception:
                flash("트랙 정보를 가져오지 못했습니다(Spotify).")

        # --- playlists에 preview_images(최대 4개 url) 넣기 ---
        for p in playlists:
            urls = []
            for tid in preview_ids_map.get(p["id"], []):
                t = track_map.get(tid)
                if not t:
                    continue
                imgs = (t.get("album", {}).get("images") or [])
                if imgs:
                    urls.append(imgs[0]["url"])  # ✅ 선명한 큰 이미지
                    # detail처럼 작은 걸 쓰고 싶으면 imgs[-1]["url"]
            p["preview_images"] = urls[:4]

        return render_template("playlist.html", playlists=playlists)


    @app.route("/playlist/create", methods=["POST"])
    def create_playlist():
        if not login_required():
            return redirect(url_for("auth.login"))
        name = request.form.get("name", "").strip()
        if not name or len(name) > 255:
            flash("플레이리스트 이름을 1~255자로 입력하세요.")
            return redirect(url_for("my_playlists"))
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO playlist(user_id, playlist_name, is_open) VALUES(%s,%s,1)", (session["user_id"], name))
            conn.commit()
            flash("플레이리스트가 생성되었습니다.")
        except Exception:
            conn.rollback()
            flash("플레이리스트 생성에 실패했습니다.")
        finally:
            conn.close()
        return redirect(url_for("my_playlists"))

    @app.route("/playlist/<int:playlist_id>")
    def playlist_detail(playlist_id: int):
        conn = get_db()
        try:
            with conn.cursor() as cur:
                # 접근 제어: 내 플레이리스트거나 공개면 OK
                cur.execute("""SELECT p.* , u.username
                                   FROM playlist p
                                   JOIN users u ON u.id=p.user_id
                                  WHERE p.id=%s""", (playlist_id,))
                pl = cur.fetchone()
                if not pl:
                    abort(404)
                is_owner = session.get("user_id") == pl["user_id"]
                if not pl["is_open"] and not is_owner:
                    abort(403)

                cur.execute("SELECT track_id FROM playlist_track WHERE playlist_id=%s ORDER BY id DESC", (playlist_id,))
                track_rows = cur.fetchall()
        finally:
            conn.close()

        track_ids = [r["track_id"] for r in track_rows]
        tracks = []
        if track_ids:
            try:
                tracks = get_tracks_by_ids(track_ids)
            except Exception:
                flash("트랙 정보를 가져오지 못했습니다(Spotify).")
        return render_template("playlist_detail.html", playlist=pl, tracks=tracks, is_owner=is_owner)

    @app.route("/playlist/<int:playlist_id>/toggle_open", methods=["POST"])
    def toggle_open(playlist_id: int):
        if not login_required():
            return redirect(url_for("auth.login"))
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id, is_open FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)
                new_val = 0 if int(pl["is_open"]) == 1 else 1
                cur.execute("UPDATE playlist SET is_open=%s WHERE id=%s", (new_val, playlist_id))
            conn.commit()
            flash("공개 설정이 변경되었습니다.")
        except Exception:
            conn.rollback()
            flash("공개 설정 변경 실패.")
        finally:
            conn.close()
        return redirect(url_for("playlist_detail", playlist_id=playlist_id))
    
    @app.route("/playlist/<int:playlist_id>/rename", methods=["POST"])
    def rename_playlist(playlist_id: int):
        if not login_required():
            return redirect(url_for("auth.login"))

        new_name = request.form.get("name", "").strip()
        if not new_name or len(new_name) > 255:
            flash("플레이리스트 이름을 1~255자로 입력하세요.")
            return redirect(url_for("playlist_detail", playlist_id=playlist_id))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)

                cur.execute("UPDATE playlist SET playlist_name=%s WHERE id=%s", (new_name, playlist_id))
            conn.commit()
            flash("플레이리스트 이름이 변경되었습니다.")
        except Exception:
            conn.rollback()
            flash("이름 변경에 실패했습니다.")
        finally:
            conn.close()

        return redirect(url_for("playlist_detail", playlist_id=playlist_id))


    @app.route("/playlist/<int:playlist_id>/delete", methods=["POST"])
    def delete_playlist(playlist_id: int):
        if not login_required():
            return redirect(url_for("auth.login"))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)

                # 연결된 트랙 먼저 삭제 (FK 걸려있을 수 있어서 안전)
                cur.execute("DELETE FROM playlist_track WHERE playlist_id=%s", (playlist_id,))
                cur.execute("DELETE FROM playlist WHERE id=%s", (playlist_id,))
            conn.commit()
            flash("플레이리스트가 삭제되었습니다.")
        except Exception:
            conn.rollback()
            flash("플레이리스트 삭제에 실패했습니다.")
            return redirect(url_for("playlist_detail", playlist_id=playlist_id))
        finally:
            conn.close()

        return redirect(url_for("my_playlists"))


    @app.route("/playlist/<int:playlist_id>/rename", methods=["POST"])
    def rename_playlist(playlist_id: int):
        if not login_required():
            return redirect(url_for("auth.login"))

        new_name = request.form.get("name", "").strip()
        if not new_name or len(new_name) > 255:
            flash("플레이리스트 이름을 1~255자로 입력하세요.")
            return redirect(url_for("playlist_detail", playlist_id=playlist_id))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)

                cur.execute("UPDATE playlist SET playlist_name=%s WHERE id=%s", (new_name, playlist_id))
            conn.commit()
            flash("플레이리스트 이름이 변경되었습니다.")
        except Exception:
            conn.rollback()
            flash("이름 변경에 실패했습니다.")
        finally:
            conn.close()

        return redirect(url_for("playlist_detail", playlist_id=playlist_id))


    @app.route("/playlist/<int:playlist_id>/delete", methods=["POST"])
    def delete_playlist(playlist_id: int):
        if not login_required():
            return redirect(url_for("auth.login"))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)

                # 연결된 트랙 먼저 삭제 (FK 걸려있을 수 있어서 안전)
                cur.execute("DELETE FROM playlist_track WHERE playlist_id=%s", (playlist_id,))
                cur.execute("DELETE FROM playlist WHERE id=%s", (playlist_id,))
            conn.commit()
            flash("플레이리스트가 삭제되었습니다.")
        except Exception:
            conn.rollback()
            flash("플레이리스트 삭제에 실패했습니다.")
            return redirect(url_for("playlist_detail", playlist_id=playlist_id))
        finally:
            conn.close()

        return redirect(url_for("my_playlists"))

    @app.route("/playlist/add_track", methods=["POST"])
    def add_track():
        if not login_required():
            return redirect(url_for("auth.login"))
        playlist_id = request.form.get("playlist_id", type=int)
        track_id = request.form.get("track_id", "").strip()

        if not playlist_id or not track_id:
            flash("잘못된 요청입니다.")
            return redirect(url_for("index"))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)
                cur.execute(
                    "INSERT IGNORE INTO playlist_track(playlist_id, track_id) VALUES(%s,%s)",
                    (playlist_id, track_id)
                )
            conn.commit()
            flash("트랙이 추가되었습니다(중복은 자동 무시).")
        except Exception:
            conn.rollback()
            flash("트랙 추가 실패.")
        finally:
            conn.close()

        return redirect(url_for("playlist_detail", playlist_id=playlist_id))

    @app.route("/playlist/<int:playlist_id>/remove_track", methods=["POST"])
    def remove_track(playlist_id: int):
        if not login_required():
            return redirect(url_for("auth.login"))
        track_id = request.form.get("track_id", "").strip()
        if not track_id:
            return redirect(url_for("playlist_detail", playlist_id=playlist_id))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM playlist WHERE id=%s", (playlist_id,))
                pl = cur.fetchone()
                if not pl or pl["user_id"] != session["user_id"]:
                    abort(403)
                cur.execute("DELETE FROM playlist_track WHERE playlist_id=%s AND track_id=%s", (playlist_id, track_id))
            conn.commit()
            flash("트랙이 삭제되었습니다.")
        except Exception:
            conn.rollback()
            flash("트랙 삭제 실패.")
        finally:
            conn.close()
        return redirect(url_for("playlist_detail", playlist_id=playlist_id))
    
    @app.route("/share")
    def share():
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT p.id, p.playlist_name, u.username,
                        (SELECT COUNT(*) FROM playlist_track pt WHERE pt.playlist_id=p.id) AS track_count
                    FROM playlist p
                    JOIN users u ON u.id=p.user_id
                    WHERE p.is_open=1
                    ORDER BY p.id DESC
                """)
                playlists = cur.fetchall()

                # 각 플레이리스트별 "최근 트랙 4개" track_id 가져오기
                preview_ids_map = {}
                for p in playlists:
                    cur.execute("""
                        SELECT track_id
                        FROM playlist_track
                        WHERE playlist_id=%s
                        ORDER BY id DESC
                        LIMIT 4
                    """, (p["id"],))
                    preview_ids_map[p["id"]] = [r["track_id"] for r in cur.fetchall()]
        finally:
            conn.close()

        # ---- Spotify에서 트랙 상세(앨범 이미지 포함) 가져오기 (한 번에 모아서 호출) ----
        all_ids = []
        for ids in preview_ids_map.values():
            all_ids.extend(ids)

        unique_ids = list(dict.fromkeys(all_ids))  # 중복 제거 + 순서 유지
        track_map = {}

        if unique_ids:
            try:
                spotify_tracks = get_tracks_by_ids(unique_ids)  # 네가 detail에서 쓰는 함수 재사용
                track_map = {t.get("id"): t for t in spotify_tracks if t and t.get("id")}
            except Exception:
                flash("트랙 정보를 가져오지 못했습니다(Spotify).")

        # ---- playlists에 preview_images(최대 4개 url) 주입 ----
        for p in playlists:
            urls = []
            for tid in preview_ids_map.get(p["id"], []):
                t = track_map.get(tid)
                if not t:
                    continue
                imgs = (t.get("album", {}).get("images") or [])
                if imgs:
                    urls.append(imgs[0]["url"])   # ✅ 선명하게: 0번(가장 큰 이미지)
                    # detail처럼 쓰려면 imgs[-1]["url"]
            p["preview_images"] = urls[:4]

        return render_template("share.html", playlists=playlists)

    @app.errorhandler(403)
    def forbidden(_):
        return render_template("error.html", code=403, message="접근 권한이 없습니다."), 403

    @app.errorhandler(404)
    def notfound(_):
        return render_template("error.html", code=404, message="페이지를 찾을 수 없습니다."), 404

    @app.get("/go/ytmusic")
    def go_ytmusic():
        spotify_url = (request.args.get("spotify_url") or "").strip()
        if not spotify_url:
            return redirect("https://www.google.com/")  # 🟢 추가: fallback

        # (선택) 간단한 검증 - 원치 않으면 제거 가능
        if "open.spotify.com" not in spotify_url:
            return redirect("https://www.google.com/")  # 🟢 추가: fallback

        try:
            r = requests.get(
                "https://api.song.link/v1-alpha.1/links",
                params={
                    "url": spotify_url,
                    "userCountry": "KR",  # 🟢 추가: 한국 기준 매핑(원하면 제거/변경)
                },
                timeout=10,
            )
            r.raise_for_status()
            data = r.json()

            links = data.get("linksByPlatform") or {}

            # 1순위: YouTube Music
            ytm = (links.get("youtubeMusic") or {}).get("url")
            if ytm:
                return redirect(ytm)

            # 2순위: 일반 YouTube 링크라도 있으면 이동
            yt = (links.get("youtube") or {}).get("url")
            if yt:
                return redirect(yt)

            # 3순위: song.link 페이지(플랫폼 선택 가능)
            page = data.get("pageUrl")
            if page:
                return redirect(page)

        except Exception:
            pass

        # 최종 fallback: YouTube Music 홈(또는 검색 URL로 바꿔도 됨)
        return redirect("https://www.google.com/")

    @app.get("/api/resolve/youtube-video")
    def resolve_youtube_video():
        """
        WHY: 클라이언트가 429(레이트리밋) 여부를 식별할 수 있도록
        Odesli 응답 코드를 그대로 전달하고 Retry-After를 JSON/헤더에 반영
        """
        spotify_url = (request.args.get("spotify_url") or "").strip()
        if not spotify_url:
            return jsonify({"videoId": None, "error": "bad_request"}), 400

        try:
            r = requests.get(
                "https://api.song.link/v1-alpha.1/links",
                params={"url": spotify_url, "userCountry": "KR"},
                timeout=10,
            )
        except requests.RequestException:
            return jsonify({"videoId": None, "error": "network"}), 502

        # Pass-through non-2xx statuses
        if not (200 <= r.status_code < 300):
            # Best effort JSON
            retry_after = r.headers.get("Retry-After")
            payload = {"videoId": None, "error": "upstream", "status": r.status_code}
            if retry_after:
                payload["retryAfter"] = retry_after
            return jsonify(payload), r.status_code

        try:
            data = r.json()
        except ValueError:
            return jsonify({"videoId": None, "error": "bad_json"}), 502

        links = (data.get("linksByPlatform") or {})
        cand = ((links.get("youtubeMusic") or {}).get("url")) or ((links.get("youtube") or {}).get("url"))
        if not cand:
            return jsonify({"videoId": None, "error": "no_mapping"}), 200

        u = urlparse(cand)
        video_id = None
        if "youtu.be" in u.netloc:
            video_id = u.path.lstrip("/") or None
        else:
            qs = parse_qs(u.query)
            video_id = (qs.get("v") or [None])[0]

        return jsonify({"videoId": video_id}), 200

    @app.route("/topic/<slug>")
    def topic_more(slug):
        TOPIC_MAP = {
            "trending_kr": {"title": "대한민국 인기 상승 곡", "queries": ["Viral 50 - South Korea", "Viral 50"]},
            "top50_kr": {"title": "Top 50 - Korea", "queries": ["Top 50 - South Korea", "Top 50"]},
            "today_hits": {"title": "Today's Top Hits", "queries": ["Today's Top Hits"]},
            "kpop": {"title": "K-Pop 핫트랙", "queries": ["K-Pop ON!", "Kpop"]},
        }
        topic = TOPIC_MAP.get(slug)
        if not topic:
            abort(404)

        tracks = get_tracks_from_playlist_search(topic["queries"], market="KR", limit=30, cache_key_prefix=f"more_{slug}")
        return render_template("topic.html", title=topic["title"], tracks=tracks)
    
    return app

app = create_app()

if __name__ == "__main__":
    app.run(host='0.0.0.0', port=5000, debug=True)
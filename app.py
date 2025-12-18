import os
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from dotenv import load_dotenv
from db import get_db
from spotify import search_tracks, get_tracks_by_ids
from auth import bp as auth_bp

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
        tracks = []
        keyword = request.args.get("keyword", "")
        page = request.args.get("page", default=1, type=int)

        playlists = []

        if session.get("user_id"):
            conn = get_db()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, playlist_name FROM playlist WHERE user_id=%s ORDER BY id DESC",
                        (session["user_id"],)
                    )
                    playlists = cur.fetchall()
            finally:
                conn.close()

        # POST로 검색하면 → GET으로 redirect
        if request.method == "POST":
            keyword = request.form.get("keyword", "").strip()
            if not keyword:
                flash("검색어를 입력하세요.")
                return redirect(url_for("index"))
            return redirect(url_for("index", keyword=keyword, page=1))

        if keyword:
            limit = 10
            offset = (page - 1) * limit
            try:
                result = search_tracks(keyword, limit=limit, offset=offset)

                tracks_data = result["tracks"]
                tracks = tracks_data["items"]

                has_next = tracks_data.get("next") is not None
                has_prev = tracks_data.get("previous") is not None

            except Exception:
                flash("Spotify API 호출에 실패했습니다.")
                tracks = []
                has_next = False
                has_prev = False
        else:
            tracks = []
            has_next = False
            has_prev = False

        return render_template(
            "index.html",
            tracks=tracks,
            keyword=keyword,
            playlists=playlists,
            page=page,
            has_next=has_next,
            has_prev=has_prev
        )


    @app.route("/playlist")
    def my_playlists():
        if not login_required():
            return redirect(url_for("auth.login"))
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT p.id, p.playlist_name, p.is_open,
                              (SELECT COUNT(*) FROM playlist_track pt WHERE pt.playlist_id=p.id) AS track_count
                         FROM playlist p
                        WHERE p.user_id=%s
                        ORDER BY p.id DESC""",
                    (session["user_id"],)
                )
                playlists = cur.fetchall()
        finally:
            conn.close()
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
                cur.execute("""SELECT p.id, p.playlist_name, u.username,
                                    (SELECT COUNT(*) FROM playlist_track pt WHERE pt.playlist_id=p.id) AS track_count
                                 FROM playlist p
                                 JOIN users u ON u.id=p.user_id
                                WHERE p.is_open=1
                                ORDER BY p.id DESC""")
                playlists = cur.fetchall()
        finally:
            conn.close()
        return render_template("share.html", playlists=playlists)

    @app.errorhandler(403)
    def forbidden(_):
        return render_template("error.html", code=403, message="접근 권한이 없습니다."), 403

    @app.errorhandler(404)
    def notfound(_):
        return render_template("error.html", code=404, message="페이지를 찾을 수 없습니다."), 404

    return app

app = create_app()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
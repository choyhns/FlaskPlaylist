from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from db import get_db
import os
import requests

# Spotify OAuth (Flask-Dance)
from flask_dance.contrib.spotify import make_spotify_blueprint, spotify

bp = Blueprint("auth", __name__)

# =========================
# Spotify OAuth Blueprint
# =========================

spotify_bp = make_spotify_blueprint(
    client_id=os.getenv("SPOTIFY_OAUTH_CLIENT_ID"),
    client_secret=os.getenv("SPOTIFY_OAUTH_CLIENT_SECRET"),
    scope="user-read-email",
    redirect_url="/login/spotify/authorized"
)

# =========================
# Validation
# =========================

def _validate_username(username: str) -> bool:
    return bool(username) and 3 <= len(username) <= 30

def _validate_pwd(pwd: str) -> bool:
    return bool(pwd) and 4 <= len(pwd) <= 60

# =========================
# Register (Local)
# =========================

@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        pwd = request.form.get("pwd", "")

        if not _validate_username(username):
            flash("아이디는 3~30자여야 합니다.")
            return render_template("register.html")

        if not _validate_pwd(pwd):
            flash("비밀번호는 4자 이상이어야 합니다.")
            return render_template("register.html")

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO users (username, pwd) VALUES (%s, %s)",
                    (username, pwd)
                )
            conn.commit()
            flash("회원가입 완료! 로그인 해주세요.")
            return redirect(url_for("auth.login"))
        except Exception:
            conn.rollback()
            flash("이미 존재하는 아이디이거나 오류가 발생했습니다.")
        finally:
            conn.close()

    return render_template("register.html")

# =========================
# Login (Local)
# =========================

@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        pwd = request.form.get("pwd", "")

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, username
                    FROM users
                    WHERE username=%s
                      AND pwd=%s
                      AND (provider IS NULL OR provider='local')
                    """,
                    (username, pwd)
                )
                user = cur.fetchone()
        finally:
            conn.close()

        if user:
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            flash(f"{user['username']}님 환영합니다!")
            return redirect(url_for("index"))

        flash("아이디/비밀번호가 올바르지 않습니다.")

    return render_template("login.html")

# =========================
# OAuth 공통 처리
# =========================

def find_or_link_oauth_user(provider, provider_id, username):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # 1️⃣ 이미 OAuth 계정인지
            cur.execute(
                """
                SELECT id, username
                FROM users
                WHERE provider=%s AND provider_id=%s
                """,
                (provider, provider_id)
            )
            user = cur.fetchone()
            if user:
                return user

            # 2️⃣ 기존 로컬 계정(provider NULL) 연동
            cur.execute(
                """
                SELECT id, username
                FROM users
                WHERE username=%s AND provider IS NULL
                """,
                (username,)
            )
            local_user = cur.fetchone()

            if local_user:
                cur.execute(
                    """
                    UPDATE users
                    SET provider=%s, provider_id=%s
                    WHERE id=%s
                    """,
                    (provider, provider_id, local_user["id"])
                )
                conn.commit()
                return local_user

            # 3️⃣ 신규 OAuth 계정
            cur.execute(
                """
                INSERT INTO users (username, pwd, provider, provider_id)
                VALUES (%s, NULL, %s, %s)
                """,
                (username, provider, provider_id)
            )
            conn.commit()
            return {
                "id": cur.lastrowid,
                "username": username
            }
    finally:
        conn.close()

# =========================
# Kakao OAuth (직접 구현)
# =========================

@bp.route("/login/kakao")
def kakao_login():
    kakao_auth_url = "https://kauth.kakao.com/oauth/authorize"
    return redirect(
        f"{kakao_auth_url}"
        f"?response_type=code"
        f"&client_id={os.getenv('KAKAO_CLIENT_ID')}"
        f"&redirect_uri={os.getenv('KAKAO_REDIRECT_URI')}"
    )

@bp.route("/login/kakao/authorized")
def kakao_authorized():
    code = request.args.get("code")
    if not code:
        flash("카카오 로그인 실패")
        return redirect(url_for("auth.login"))

    # 1️⃣ 토큰 요청
    token_resp = requests.post(
        "https://kauth.kakao.com/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": os.getenv("KAKAO_CLIENT_ID"),
            "client_secret": os.getenv("KAKAO_CLIENT_SECRET"),
            "redirect_uri": os.getenv("KAKAO_REDIRECT_URI"),
            "code": code,
        },
    ).json()

    access_token = token_resp.get("access_token")
    if not access_token:
        flash("카카오 토큰 발급 실패")
        return redirect(url_for("auth.login"))

    # 2️⃣ 사용자 정보 요청
    user_resp = requests.get(
        "https://kapi.kakao.com/v2/user/me",
        headers={"Authorization": f"Bearer {access_token}"},
    ).json()

    kakao_user_id = str(user_resp["id"])
    nickname = user_resp["properties"]["nickname"]

    user = find_or_link_oauth_user(
        provider="kakao",
        provider_id=kakao_user_id,
        username=nickname
    )

    session["user_id"] = user["id"]
    session["username"] = user["username"]
    flash("카카오 로그인 성공!")
    return redirect(url_for("index"))

# =========================
# Logout
# =========================

@bp.route("/logout")
def logout():
    session.clear()
    flash("로그아웃되었습니다.")
    return redirect(url_for("index"))
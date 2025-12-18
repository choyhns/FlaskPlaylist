# Playlist Share (Flask · Jinja2 · MariaDB · Spotify Web API App Token)

## 1) 준비물
- Python 3.10+ 권장
- MariaDB
- Spotify Developer Dashboard에서 Client ID/Secret 발급

## 2) 설치
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## 3) DB 생성/테이블 생성
MariaDB에 접속 후:
```sql
SOURCE init.sql;
```

## 4) 환경변수 설정
`.env.example`을 `.env`로 복사 후 값 채우기:
- FLASK_SECRET_KEY
- DB_HOST/DB_USER/DB_PASSWORD/DB_NAME
- SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET

## 5) 실행
```bash
python app.py
```
브라우저에서 `http://127.0.0.1:5000` 접속

## 6) 기능
- 회원가입/로그인/로그아웃
- 트랙 검색 (Spotify App Token)
- 플레이리스트 생성
- 트랙 추가/삭제
- 플레이리스트 공개/비공개 토글
- 공개 플레이리스트 공유 페이지
- 플레이리스트 상세에서 YouTube 검색 링크 제공

## 7) Cloudtype 배포 힌트
- `requirements.txt`, `Procfile` 포함
- 시작 명령 예: `gunicorn app:app`
- 환경변수(.env 내용)를 Cloudtype 환경 변수로 등록

import os
import pymysql
from pymysql.cursors import DictCursor

def get_db():
    return pymysql.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", "비밀번호"),
        db=os.getenv("DB_NAME", "playlist"),
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
    )

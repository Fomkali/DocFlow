"""Optional local accounts for a shared DocFlow workspace."""
import argparse
import getpass
import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

COOKIE = 'docflow_session'
LIFETIME = 8 * 3600


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000)


def configure(path, username, role, password):
    username = username.strip()
    if not 1 <= len(username) <= 80 or not 10 <= len(password) <= 256:
        raise ValueError('Укажите логин до 80 символов и пароль от 10 до 256 символов.')
    if role != 'admin' and not path.exists():
        raise ValueError('Сначала создайте администратора с ролью admin.')
    salt = secrets.token_bytes(16)
    digest = password_hash(password, salt)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("""CREATE TABLE IF NOT EXISTS accounts (
            username TEXT PRIMARY KEY, role TEXT CHECK(role IN ('admin','staff')),
            salt BLOB NOT NULL, digest BLOB NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS sessions (
            token BLOB PRIMARY KEY, username TEXT NOT NULL, expires INTEGER NOT NULL)""")
        db.execute('INSERT OR REPLACE INTO accounts VALUES (?,?,?,?)', (username, role, salt, digest))
        if not db.execute("SELECT 1 FROM accounts WHERE role='admin'").fetchone():
            raise ValueError('Нужен хотя бы один администратор. Сначала создайте его с ролью admin.')
        db.execute('DELETE FROM sessions WHERE username=?', (username,))


def session_key(request):
    return hashlib.sha256(request.cookies.get(COOKIE, '').encode()).digest()


def current_user(path, key):
    if not path.exists():
        return {'enabled': False}
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("""SELECT username, role FROM sessions JOIN accounts USING(username)
                          WHERE token=? AND expires>?""", (key, time.time())).fetchone()
    if row:
        return {'enabled': True, 'username': row[0], 'role': row[1]}
    return {'enabled': True}


def install_accounts(app: FastAPI, data: Path):
    path = data / 'accounts.sqlite3'

    @app.middleware('http')
    async def authorize(request: Request, call_next):
        route = request.url.path
        if route.startswith('/api/') and route not in {'/api/health', '/api/session'}:
            user = await run_in_threadpool(current_user, path, session_key(request))
            if user['enabled']:
                if 'role' not in user:
                    return JSONResponse({'detail': 'Войдите в DocFlow.'}, status_code=401,
                                        headers={'X-DocFlow-Login': '1'})
                if request.method == 'DELETE' and user['role'] != 'admin':
                    return JSONResponse({'detail': 'Удалять документы может администратор.'}, status_code=403)
        return await call_next(request)

    @app.get('/api/session')
    def session(request: Request):
        return current_user(path, session_key(request))

    @app.post('/api/session')
    def login(payload: Login, request: Request, response: Response):
        if not path.exists():
            raise HTTPException(409, 'Учётные записи не настроены.')
        username = payload.username.strip()
        with closing(sqlite3.connect(path)) as db, db:
            row = db.execute('SELECT salt,digest FROM accounts WHERE username=?', (username,)).fetchone()
            digest = password_hash(payload.password, row[0] if row else secrets.token_bytes(16))
            if not row or not secrets.compare_digest(row[1], digest):
                raise HTTPException(401, 'Проверьте логин и пароль.')
            token = secrets.token_urlsafe(32)
            db.execute('DELETE FROM sessions WHERE token=? OR expires<=?', (session_key(request), time.time()))
            created = db.execute("""INSERT INTO sessions SELECT ?,username,? FROM accounts
                                    WHERE username=? AND digest=?""",
                                 (hashlib.sha256(token.encode()).digest(), int(time.time()) + LIFETIME,
                                  username, digest))
            if not created.rowcount:
                raise HTTPException(409, 'Данные аккаунта изменились. Войдите снова.')
        secure = request.url.scheme == 'https' or request.url.hostname.endswith('.trycloudflare.com')
        response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True, secure=secure, samesite='strict')
        return {'ok': True}

    @app.delete('/api/session')
    def logout(request: Request, response: Response):
        if path.exists():
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('DELETE FROM sessions WHERE token=?', (session_key(request),))
        response.delete_cookie(COOKIE)
        return {'ok': True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Создать или обновить локальную учётную запись DocFlow')
    parser.add_argument('username')
    parser.add_argument('role', choices=['admin', 'staff'])
    args = parser.parse_args()
    password = getpass.getpass('Новый пароль: ')
    if password != getpass.getpass('Повторите пароль: '):
        parser.error('Пароли не совпадают.')
    directory = Path(os.environ.get('DOCCHECK_DATA_DIR', Path(__file__).resolve().parents[1] / 'data'))
    try:
        configure(directory / 'accounts.sqlite3', args.username, args.role, password)
    except ValueError as error:
        parser.error(str(error))
    print('Учётная запись сохранена.')

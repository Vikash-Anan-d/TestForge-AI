"""Local accounts. Each account has its own SQLite workspace."""
import hashlib
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager, closing
from contextvars import ContextVar
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

directory = Path(os.getenv("FORGE_DATA", Path(__file__).parent / "data"))
directory.mkdir(parents=True, exist_ok=True)
workspace = ContextVar("workspace")
router = APIRouter()
hasher = PasswordHasher()


@contextmanager
def accounts():
    with closing(sqlite3.connect(directory / "accounts.sqlite")) as conn, conn:
        yield conn


with accounts() as db:
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, password TEXT, folder TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, name TEXT, expires REAL);
    """)


class Credentials(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,32}$")
    password: str = Field(min_length=10, max_length=128)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def identity(request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    with accounts() as db:
        return db.execute("""SELECT users.name,folder FROM sessions JOIN users USING(name)
            WHERE digest=? AND expires>?""", (digest(token), time.time())).fetchone()


def session(name):
    token = secrets.token_urlsafe(32)
    with accounts() as db:
        db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), name, time.time()+28800))
    return {"name": name, "token": token}


@router.post("/register")
def register(user: Credentials):
    name = user.name.lower()
    try:
        with accounts() as db:
            db.execute("INSERT INTO users VALUES(?,?,?)",
                       (name, hasher.hash(user.password), secrets.token_hex(16)))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Choose a different username.")
    return session(name)


@router.post("/login")
def login(user: Credentials):
    name = user.name.lower()
    with accounts() as db:
        row = db.execute("SELECT password FROM users WHERE name=?", (name,)).fetchone()
    try:
        if row and hasher.verify(row[0], user.password):
            return session(name)
    except VerifyMismatchError:
        pass
    raise HTTPException(401, "Incorrect username or password.")


@router.post("/logout")
def logout(request: Request):
    with accounts() as db:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        db.execute("DELETE FROM sessions WHERE digest=?", (digest(token),))
    return {"ok": True}


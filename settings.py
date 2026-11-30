"""Пользовательские настройки и список наблюдения в SQLite."""

import sqlite3
from contextlib import closing, contextmanager


class Settings:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS preferences (
                    user_id INTEGER PRIMARY KEY,
                    detailed INTEGER NOT NULL CHECK (detailed IN (0, 1))
                );
                CREATE TABLE IF NOT EXISTS watchlist (
                    user_id INTEGER NOT NULL,
                    ticker TEXT NOT NULL,
                    PRIMARY KEY (user_id, ticker)
                );
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def detailed(self, user_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT detailed FROM preferences WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return True if row is None else bool(row[0])

    def set_mode(self, user_id, detailed):
        with self.connect() as db:
            db.execute(
                "INSERT INTO preferences VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE "
                "SET detailed = excluded.detailed",
                (user_id, int(detailed)),
            )

    def watchlist(self, user_id):
        with self.connect() as db:
            rows = db.execute(
                "SELECT ticker FROM watchlist WHERE user_id = ? "
                "ORDER BY ticker",
                (user_id,),
            ).fetchall()
        return tuple(row[0] for row in rows)

    def add(self, user_id, ticker):
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO watchlist VALUES (?, ?)",
                (user_id, ticker),
            )

    def remove(self, user_id, ticker):
        with self.connect() as db:
            result = db.execute(
                "DELETE FROM watchlist WHERE user_id = ? AND ticker = ?",
                (user_id, ticker),
            )
            return result.rowcount > 0

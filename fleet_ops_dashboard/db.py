from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "fleet_ops_demo.db"

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS contractors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    region TEXT NOT NULL,
    specialty TEXT NOT NULL,
    tier TEXT NOT NULL,
    joined_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS eval_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_ref TEXT NOT NULL,
    customer TEXT NOT NULL,
    environment TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    created_at TEXT NOT NULL,
    due_at TEXT NOT NULL,
    base_rate_cents INTEGER NOT NULL,
    policy_version TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES eval_tasks(id),
    contractor_id INTEGER NOT NULL REFERENCES contractors(id),
    submitted_at TEXT NOT NULL,
    turnaround_minutes INTEGER NOT NULL,
    contractor_score REAL NOT NULL,
    confidence REAL NOT NULL,
    auto_flags INTEGER NOT NULL DEFAULT 0,
    queue_priority TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT 'awaiting_qa'
);

CREATE TABLE IF NOT EXISTS qa_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL UNIQUE REFERENCES submissions(id),
    qa_reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    qa_score REAL NOT NULL,
    verdict TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    notes TEXT NOT NULL,
    payout_delta_cents INTEGER NOT NULL DEFAULT 0,
    dispute_status TEXT NOT NULL DEFAULT 'none',
    qa_minutes INTEGER NOT NULL DEFAULT 0
);
"""


def get_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(force_reset: bool = False) -> None:
    if force_reset and DB_PATH.exists():
        DB_PATH.unlink()

    with get_connection() as connection:
        connection.executescript(SCHEMA_SQL)
        existing_contractors = connection.execute(
            "SELECT COUNT(*) AS count FROM contractors"
        ).fetchone()["count"]
        if existing_contractors == 0:
            from .seed import seed_database

            seed_database(connection)


def query_df(sql: str, params: Iterable[Any] | None = None) -> pd.DataFrame:
    with get_connection() as connection:
        return pd.read_sql_query(sql, connection, params=params or ())


def execute(sql: str, params: Iterable[Any] | None = None) -> None:
    with get_connection() as connection:
        connection.execute(sql, params or ())
        connection.commit()


def record_qa_review(
    submission_id: int,
    qa_reviewer: str,
    reviewed_at: str,
    qa_score: float,
    verdict: str,
    issue_type: str,
    notes: str,
    payout_delta_cents: int,
    dispute_status: str,
    qa_minutes: int,
) -> None:
    outcome = "qa_passed" if verdict == "pass" else "qa_failed"

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO qa_reviews (
                submission_id,
                qa_reviewer,
                reviewed_at,
                qa_score,
                verdict,
                issue_type,
                notes,
                payout_delta_cents,
                dispute_status,
                qa_minutes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(submission_id) DO UPDATE SET
                qa_reviewer = excluded.qa_reviewer,
                reviewed_at = excluded.reviewed_at,
                qa_score = excluded.qa_score,
                verdict = excluded.verdict,
                issue_type = excluded.issue_type,
                notes = excluded.notes,
                payout_delta_cents = excluded.payout_delta_cents,
                dispute_status = excluded.dispute_status,
                qa_minutes = excluded.qa_minutes
            """,
            (
                submission_id,
                qa_reviewer,
                reviewed_at,
                qa_score,
                verdict,
                issue_type,
                notes,
                payout_delta_cents,
                dispute_status,
                qa_minutes,
            ),
        )
        connection.execute(
            "UPDATE submissions SET outcome = ? WHERE id = ?",
            (outcome, submission_id),
        )
        connection.commit()

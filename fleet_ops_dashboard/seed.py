from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta


CONTRACTORS = [
    ("Amira Santos", "LATAM", "Support workflows", "Gold", 0.97),
    ("Jordan Kim", "North America", "CRM admin tasks", "Gold", 0.95),
    ("Mei Lin", "APAC", "Billing operations", "Silver", 0.92),
    ("Samuel Okoro", "EMEA", "Ticket triage", "Silver", 0.91),
    ("Priya Nair", "APAC", "RevOps workflows", "Gold", 0.96),
    ("Diego Alvarez", "LATAM", "Finance back-office", "Bronze", 0.87),
    ("Hannah Brooks", "North America", "Support workflows", "Silver", 0.9),
    ("Youssef Haddad", "EMEA", "Risk review", "Bronze", 0.85),
    ("Ava Chen", "North America", "CRM admin tasks", "Gold", 0.98),
    ("Lina Petrov", "EMEA", "Billing operations", "Silver", 0.89),
]

CUSTOMERS = [
    ("Apex CRM", "Salesforce clone"),
    ("Helix Support", "Zendesk clone"),
    ("Northstar Finance", "Stripe dashboard clone"),
    ("Orbit Ops", "SAP procurement clone"),
]

DIFFICULTY_BASE_RATE = {
    "Easy": 850,
    "Medium": 1200,
    "Hard": 1800,
}

QA_REVIEWERS = ["Riya", "Marcus", "Leah", "Noah"]
FAILED_ISSUES = [
    "Incorrect rubric application",
    "Missed critical agent error",
    "Inconsistent grading rationale",
    "Submission incomplete",
]
PASS_ISSUES = [
    "No issue",
    "Minor calibration note",
    "Strong edge-case handling",
]


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(value, maximum))


def queue_priority(auto_flags: int, contractor_skill: float, difficulty: str) -> str:
    difficulty_weight = {"Easy": 0, "Medium": 1, "Hard": 2}[difficulty]
    score = auto_flags + difficulty_weight + (1 if contractor_skill < 0.9 else 0)
    if score >= 5:
        return "Critical"
    if score >= 3:
        return "High"
    if score >= 2:
        return "Medium"
    return "Low"


def seed_database(connection: sqlite3.Connection) -> None:
    rng = random.Random(7)
    now = datetime.now().replace(minute=0, second=0, microsecond=0)

    contractor_ids: list[tuple[int, float]] = []
    for index, (name, region, specialty, tier, skill) in enumerate(CONTRACTORS, start=1):
        joined_at = now - timedelta(days=160 - index * 9)
        cursor = connection.execute(
            """
            INSERT INTO contractors (name, region, specialty, tier, joined_at, active)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (name, region, specialty, tier, joined_at.isoformat()),
        )
        contractor_ids.append((cursor.lastrowid, skill))

    for task_number in range(1, 121):
        customer, environment = rng.choice(CUSTOMERS)
        difficulty = rng.choices(
            population=["Easy", "Medium", "Hard"],
            weights=[0.35, 0.45, 0.2],
            k=1,
        )[0]
        contractor_id, skill = rng.choice(contractor_ids)

        created_at = now - timedelta(
            days=rng.randint(0, 20),
            hours=rng.randint(3, 20),
        )
        turnaround_minutes = rng.randint(9, 70)
        submitted_at = created_at + timedelta(minutes=turnaround_minutes)
        due_at = created_at + timedelta(hours=rng.randint(6, 28))

        base_rate_cents = DIFFICULTY_BASE_RATE[difficulty] + rng.choice([0, 0, 100, 200])
        contractor_score = clamp(
            rng.normalvariate(skill * 100, 5.5),
            68,
            99,
        )
        confidence = clamp(rng.normalvariate(0.87, 0.07), 0.58, 0.99)
        auto_flags = rng.choices([0, 1, 2, 3], weights=[0.32, 0.33, 0.22, 0.13], k=1)[0]
        priority = queue_priority(auto_flags, skill, difficulty)

        task_cursor = connection.execute(
            """
            INSERT INTO eval_tasks (
                external_ref,
                customer,
                environment,
                difficulty,
                created_at,
                due_at,
                base_rate_cents,
                policy_version,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, '2026.04', 'completed')
            """,
            (
                f"EVAL-{task_number:04d}",
                customer,
                environment,
                difficulty,
                created_at.isoformat(),
                due_at.isoformat(),
                base_rate_cents,
            ),
        )

        submission_cursor = connection.execute(
            """
            INSERT INTO submissions (
                task_id,
                contractor_id,
                submitted_at,
                turnaround_minutes,
                contractor_score,
                confidence,
                auto_flags,
                queue_priority,
                outcome
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'awaiting_qa')
            """,
            (
                task_cursor.lastrowid,
                contractor_id,
                submitted_at.isoformat(),
                turnaround_minutes,
                round(contractor_score, 1),
                round(confidence, 2),
                auto_flags,
                priority,
            ),
        )

        should_review = submitted_at < now - timedelta(days=1) and rng.random() < 0.72
        if not should_review:
            continue

        qa_score = clamp(
            contractor_score + rng.normalvariate(0, 6),
            60,
            100,
        )
        fail_threshold = 84 if difficulty == "Hard" else 82
        fail_bias = auto_flags >= 2 or skill < 0.89
        failed = qa_score < fail_threshold or (fail_bias and rng.random() < 0.22)
        verdict = "fail" if failed else "pass"
        reviewed_at = submitted_at + timedelta(hours=rng.randint(2, 48))
        issue_type = rng.choice(FAILED_ISSUES if failed else PASS_ISSUES)

        if failed:
            payout_delta_cents = -int(base_rate_cents * rng.uniform(0.25, 0.65))
            dispute_status = "open" if rng.random() < 0.28 else "resolved"
            notes = (
                "Agent behavior was not graded against the latest rubric; "
                "contractor payout should be reduced pending recalibration."
            )
        else:
            payout_delta_cents = rng.choice([0, 0, 0, 100, 150])
            dispute_status = "none"
            notes = (
                "Review aligns with policy. Safe to include in the next payout run."
                if payout_delta_cents == 0
                else "High-quality review with strong rationale; included small calibration bonus."
            )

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
            """,
            (
                submission_cursor.lastrowid,
                rng.choice(QA_REVIEWERS),
                reviewed_at.isoformat(),
                round(qa_score, 1),
                verdict,
                issue_type,
                notes,
                payout_delta_cents,
                dispute_status,
                rng.randint(4, 18),
            ),
        )
        connection.execute(
            "UPDATE submissions SET outcome = ? WHERE id = ?",
            ("qa_failed" if failed else "qa_passed", submission_cursor.lastrowid),
        )

    connection.commit()

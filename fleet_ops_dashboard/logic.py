from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from .db import query_df


def format_currency(value: float) -> str:
    return f"${value:,.0f}"


def current_week_window(reference: datetime | None = None) -> tuple[datetime, datetime]:
    anchor = reference or datetime.now()
    week_start = anchor - timedelta(days=anchor.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    week_end = week_start + timedelta(days=6, hours=23, minutes=59, seconds=59)
    return week_start, week_end


def load_operations_frame() -> pd.DataFrame:
    frame = query_df(
        """
        SELECT
            s.id AS submission_id,
            s.submitted_at,
            s.turnaround_minutes,
            s.contractor_score,
            s.confidence,
            s.auto_flags,
            s.queue_priority,
            s.outcome,
            c.id AS contractor_id,
            c.name AS contractor_name,
            c.region,
            c.specialty,
            c.tier,
            c.joined_at,
            t.external_ref,
            t.customer,
            t.environment,
            t.difficulty,
            t.created_at,
            t.due_at,
            t.base_rate_cents,
            t.policy_version,
            q.qa_reviewer,
            q.reviewed_at,
            q.qa_score,
            q.verdict,
            q.issue_type,
            q.notes,
            q.payout_delta_cents,
            q.dispute_status,
            q.qa_minutes
        FROM submissions s
        JOIN contractors c ON c.id = s.contractor_id
        JOIN eval_tasks t ON t.id = s.task_id
        LEFT JOIN qa_reviews q ON q.submission_id = s.id
        """
    )

    if frame.empty:
        return frame

    for column in ["submitted_at", "created_at", "due_at", "reviewed_at", "joined_at"]:
        frame[column] = pd.to_datetime(frame[column], errors="coerce")

    frame["base_rate_usd"] = frame["base_rate_cents"] / 100
    frame["payout_delta_cents"] = frame["payout_delta_cents"].fillna(0)
    frame["payout_delta_usd"] = frame["payout_delta_cents"] / 100
    frame["qa_completed"] = frame["verdict"].notna()
    frame["is_failed"] = frame["verdict"].eq("fail")
    frame["is_pending"] = ~frame["qa_completed"]
    frame["is_open_dispute"] = frame["dispute_status"].eq("open")
    frame["qa_gap"] = frame["qa_score"] - frame["contractor_score"]
    frame["age_hours"] = (
        pd.Timestamp.now().tz_localize(None) - frame["submitted_at"]
    ).dt.total_seconds() / 3600

    difficulty_weight = frame["difficulty"].map({"Easy": 8, "Medium": 15, "Hard": 24})
    tier_weight = frame["tier"].map({"Gold": -4, "Silver": 3, "Bronze": 8})
    pending_age_weight = (frame["age_hours"] / 12).clip(lower=0, upper=10)
    frame["risk_score"] = (
        frame["auto_flags"] * 12
        + difficulty_weight
        + tier_weight
        + pending_age_weight
        + frame["is_open_dispute"].astype(int) * 18
    ).round(1)

    return frame


def overview_metrics(frame: pd.DataFrame) -> dict[str, float]:
    if frame.empty:
        return {
            "active_contractors": 0,
            "pending_reviews": 0,
            "open_disputes": 0,
            "weekly_payout": 0.0,
            "qa_pass_rate": 0.0,
            "high_risk_cases": 0,
        }

    week_start, week_end = current_week_window()
    payout_frame = build_payout_ledger(frame, week_start, week_end)
    reviewed = frame[frame["qa_completed"]]

    return {
        "active_contractors": int(frame["contractor_id"].nunique()),
        "pending_reviews": int(frame["is_pending"].sum()),
        "open_disputes": int(frame["is_open_dispute"].sum()),
        "weekly_payout": float(payout_frame["final_payout_usd"].sum()) if not payout_frame.empty else 0.0,
        "qa_pass_rate": float((reviewed["verdict"] == "pass").mean() * 100) if not reviewed.empty else 0.0,
        "high_risk_cases": int((frame["risk_score"] >= 45).sum()),
    }


def build_qa_queue(frame: pd.DataFrame) -> pd.DataFrame:
    queue = frame[frame["is_pending"]].copy()
    if queue.empty:
        return queue

    queue = queue.sort_values(["risk_score", "submitted_at"], ascending=[False, True])
    queue["base_rate_usd"] = queue["base_rate_usd"].map(lambda value: round(value, 2))
    queue["submitted_at"] = queue["submitted_at"].dt.strftime("%Y-%m-%d %H:%M")
    queue["confidence"] = (queue["confidence"] * 100).round(0)

    return queue[
        [
            "submission_id",
            "external_ref",
            "contractor_name",
            "tier",
            "customer",
            "environment",
            "difficulty",
            "queue_priority",
            "auto_flags",
            "confidence",
            "risk_score",
            "base_rate_usd",
            "submitted_at",
        ]
    ]


def build_contractor_rollup(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame

    grouped = (
        frame.groupby(["contractor_id", "contractor_name", "region", "specialty", "tier"], as_index=False)
        .agg(
            tasks_completed=("submission_id", "count"),
            pending_reviews=("is_pending", "sum"),
            open_disputes=("is_open_dispute", "sum"),
            avg_turnaround_min=("turnaround_minutes", "mean"),
            qa_coverage=("qa_completed", "mean"),
            qa_pass_rate=("verdict", lambda values: (values == "pass").mean() if values.notna().any() else 0.0),
            avg_qa_gap=("qa_gap", "mean"),
            gross_earnings_usd=("base_rate_usd", "sum"),
        )
        .fillna({"avg_qa_gap": 0.0})
    )

    grouped["avg_turnaround_min"] = grouped["avg_turnaround_min"].round(1)
    grouped["qa_coverage"] = (grouped["qa_coverage"] * 100).round(0)
    grouped["qa_pass_rate"] = (grouped["qa_pass_rate"] * 100).round(0)
    grouped["avg_qa_gap"] = grouped["avg_qa_gap"].round(1)
    grouped["gross_earnings_usd"] = grouped["gross_earnings_usd"].round(2)
    return grouped.sort_values(["qa_pass_rate", "pending_reviews"], ascending=[False, True])


def build_contractor_history(frame: pd.DataFrame, contractor_id: int) -> pd.DataFrame:
    contractor_frame = frame[frame["contractor_id"] == contractor_id].copy()
    if contractor_frame.empty:
        return contractor_frame

    contractor_frame = contractor_frame.sort_values("submitted_at", ascending=False)
    contractor_frame["submitted_at"] = contractor_frame["submitted_at"].dt.strftime("%Y-%m-%d %H:%M")
    contractor_frame["reviewed_at"] = contractor_frame["reviewed_at"].dt.strftime("%Y-%m-%d %H:%M")
    contractor_frame["confidence"] = (contractor_frame["confidence"] * 100).round(0)
    contractor_frame["base_rate_usd"] = contractor_frame["base_rate_usd"].round(2)
    contractor_frame["qa_gap"] = contractor_frame["qa_gap"].round(1)
    return contractor_frame[
        [
            "submission_id",
            "external_ref",
            "customer",
            "environment",
            "difficulty",
            "submitted_at",
            "reviewed_at",
            "turnaround_minutes",
            "contractor_score",
            "qa_score",
            "qa_gap",
            "verdict",
            "issue_type",
            "confidence",
            "base_rate_usd",
            "dispute_status",
        ]
    ]


def build_payout_ledger(
    frame: pd.DataFrame,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> pd.DataFrame:
    if frame.empty:
        return frame

    ledger = frame.copy()
    if start_date is not None:
        ledger = ledger[ledger["submitted_at"] >= pd.Timestamp(start_date)]
    if end_date is not None:
        ledger = ledger[ledger["submitted_at"] <= pd.Timestamp(end_date)]
    if ledger.empty:
        return ledger

    def quality_bonus(group: pd.DataFrame) -> int:
        reviewed = group[group["qa_completed"]]
        if len(group) < 5 or reviewed.empty:
            return 0
        pass_rate = (reviewed["verdict"] == "pass").mean()
        if pass_rate >= 0.97:
            return int(group["base_rate_cents"].sum() * 0.07)
        if pass_rate >= 0.92:
            return int(group["base_rate_cents"].sum() * 0.03)
        return 0

    def speed_bonus(group: pd.DataFrame) -> int:
        reviewed = group[group["qa_completed"]]
        if reviewed.empty:
            return 0
        pass_rate = (reviewed["verdict"] == "pass").mean()
        median_turnaround = group["turnaround_minutes"].median()
        if pass_rate >= 0.9 and median_turnaround <= 24:
            return min(int(group["base_rate_cents"].sum() * 0.02), 1800)
        return 0

    payout_rows: list[dict[str, float | int | str]] = []
    for _, group in ledger.groupby(["contractor_id", "contractor_name", "tier", "region"], sort=True):
        base_earnings_cents = int(group["base_rate_cents"].sum())
        adjustments_cents = int(group["payout_delta_cents"].sum())
        holdback_cents = int(group.loc[group["dispute_status"] == "open", "base_rate_cents"].sum())
        quality_bonus_cents = quality_bonus(group)
        speed_bonus_cents = speed_bonus(group)
        final_payout_cents = (
            base_earnings_cents
            + adjustments_cents
            + quality_bonus_cents
            + speed_bonus_cents
            - holdback_cents
        )

        reviewed = group[group["qa_completed"]]
        payout_rows.append(
            {
                "contractor_id": int(group["contractor_id"].iloc[0]),
                "contractor_name": group["contractor_name"].iloc[0],
                "tier": group["tier"].iloc[0],
                "region": group["region"].iloc[0],
                "tasks": int(len(group)),
                "base_earnings_usd": round(base_earnings_cents / 100, 2),
                "quality_bonus_usd": round(quality_bonus_cents / 100, 2),
                "speed_bonus_usd": round(speed_bonus_cents / 100, 2),
                "qa_adjustments_usd": round(adjustments_cents / 100, 2),
                "dispute_holdback_usd": round(holdback_cents / 100, 2),
                "qa_pass_rate": round(((reviewed["verdict"] == "pass").mean() * 100) if not reviewed.empty else 0, 0),
                "final_payout_usd": round(final_payout_cents / 100, 2),
            }
        )

    ledger_frame = pd.DataFrame(payout_rows)
    return ledger_frame.sort_values("final_payout_usd", ascending=False)


def chart_data(frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    if frame.empty:
        return {"customer_quality": frame, "daily_volume": frame}

    customer_quality = (
        frame[frame["qa_completed"]]
        .groupby("customer", as_index=False)
        .agg(
            reviews=("submission_id", "count"),
            qa_pass_rate=("verdict", lambda values: (values == "pass").mean() * 100),
        )
        .sort_values("qa_pass_rate", ascending=False)
    )

    daily_volume = (
        frame.assign(submission_day=frame["submitted_at"].dt.date)
        .groupby("submission_day", as_index=False)
        .agg(
            submissions=("submission_id", "count"),
            pending_reviews=("is_pending", "sum"),
        )
        .sort_values("submission_day")
    )

    return {
        "customer_quality": customer_quality,
        "daily_volume": daily_volume,
    }

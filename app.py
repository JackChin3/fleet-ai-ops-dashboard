from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd
import plotly.express as px
import streamlit as st

from fleet_ops_dashboard.db import initialize_database, record_qa_review
from fleet_ops_dashboard.logic import (
    build_contractor_history,
    build_contractor_rollup,
    build_payout_ledger,
    build_qa_queue,
    chart_data,
    current_week_window,
    format_currency,
    load_operations_frame,
    overview_metrics,
)

st.set_page_config(
    page_title="Fleet AI Ops Dashboard",
    page_icon=":bar_chart:",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def load_frame(reset_counter: int) -> pd.DataFrame:
    del reset_counter
    return load_operations_frame()


def refresh_data() -> None:
    st.cache_data.clear()


initialize_database()

if "reset_counter" not in st.session_state:
    st.session_state.reset_counter = 0

with st.sidebar:
    st.title("Fleet AI Ops")
    st.caption("Contractor QA and payout proof-of-work")

    if st.button("Reset demo data", use_container_width=True):
        initialize_database(force_reset=True)
        st.session_state.reset_counter += 1
        refresh_data()
        st.rerun()

    week_start, week_end = current_week_window()
    st.markdown("**Default payout window**")
    st.write(f"{week_start:%b %d, %Y} - {week_end:%b %d, %Y}")

frame = load_frame(st.session_state.reset_counter)
metrics = overview_metrics(frame)
charts = chart_data(frame)
qa_queue = build_qa_queue(frame)
contractor_rollup = build_contractor_rollup(frame)

st.title("Contractor QA & Payout Dashboard")
st.caption(
    "A lightweight internal tool for Fleet AI's HITL operations bottleneck: audit risky contractor work, "
    "track quality drift, and produce payout-ready ledgers from the same workflow."
)

metric_columns = st.columns(6)
metric_columns[0].metric("Active contractors", metrics["active_contractors"])
metric_columns[1].metric("Pending QA", metrics["pending_reviews"])
metric_columns[2].metric("Open disputes", metrics["open_disputes"])
metric_columns[3].metric("Weekly payout", format_currency(metrics["weekly_payout"]))
metric_columns[4].metric("QA pass rate", f"{metrics['qa_pass_rate']:.0f}%")
metric_columns[5].metric("High-risk cases", metrics["high_risk_cases"])

overview_tab, queue_tab, contractors_tab, payouts_tab, notes_tab = st.tabs(
    ["Overview", "QA Queue", "Contractors", "Payout Run", "Design Notes"]
)

with overview_tab:
    left, right = st.columns([1.2, 1])

    with left:
        st.subheader("Quality by customer environment")
        customer_quality = charts["customer_quality"]
        if customer_quality.empty:
            st.info("No reviewed submissions yet.")
        else:
            customer_chart = px.bar(
                customer_quality,
                x="customer",
                y="qa_pass_rate",
                text="reviews",
                color="qa_pass_rate",
                color_continuous_scale="Blues",
                range_y=[0, 100],
            )
            customer_chart.update_layout(
                xaxis_title="Customer",
                yaxis_title="QA pass rate (%)",
                coloraxis_showscale=False,
                margin=dict(l=10, r=10, t=10, b=10),
            )
            st.plotly_chart(customer_chart, use_container_width=True)

    with right:
        st.subheader("Submission volume")
        daily_volume = charts["daily_volume"]
        volume_chart = px.line(
            daily_volume,
            x="submission_day",
            y=["submissions", "pending_reviews"],
            markers=True,
        )
        volume_chart.update_layout(
            xaxis_title="Day",
            yaxis_title="Count",
            legend_title="",
            margin=dict(l=10, r=10, t=10, b=10),
        )
        st.plotly_chart(volume_chart, use_container_width=True)

    st.subheader("Where ops should focus next")
    risk_snapshot = frame.sort_values("risk_score", ascending=False).head(10).copy()
    if not risk_snapshot.empty:
        risk_snapshot["submitted_at"] = risk_snapshot["submitted_at"].dt.strftime("%Y-%m-%d %H:%M")
        st.dataframe(
            risk_snapshot[
                [
                    "submission_id",
                    "external_ref",
                    "contractor_name",
                    "customer",
                    "environment",
                    "queue_priority",
                    "risk_score",
                    "auto_flags",
                    "submitted_at",
                    "dispute_status",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

with queue_tab:
    st.subheader("Risk-prioritized QA queue")

    if qa_queue.empty:
        st.success("No submissions are waiting for QA.")
    else:
        filter_columns = st.columns(3)
        priority_filter = filter_columns[0].multiselect(
            "Priority",
            options=sorted(qa_queue["queue_priority"].unique()),
            default=sorted(qa_queue["queue_priority"].unique()),
        )
        environment_filter = filter_columns[1].multiselect(
            "Environment",
            options=sorted(qa_queue["environment"].unique()),
            default=sorted(qa_queue["environment"].unique()),
        )
        contractor_filter = filter_columns[2].multiselect(
            "Contractor",
            options=sorted(qa_queue["contractor_name"].unique()),
            default=sorted(qa_queue["contractor_name"].unique()),
        )

        filtered_queue = qa_queue[
            qa_queue["queue_priority"].isin(priority_filter)
            & qa_queue["environment"].isin(environment_filter)
            & qa_queue["contractor_name"].isin(contractor_filter)
        ]

        st.dataframe(filtered_queue, use_container_width=True, hide_index=True)

        selection_options = {
            f"#{row.submission_id} · {row.contractor_name} · {row.customer}": row.submission_id
            for row in filtered_queue.itertuples()
        }

        if selection_options:
            selected_label = st.selectbox("Submission to review", options=list(selection_options))
            selected_submission_id = selection_options[selected_label]
            selected_row = frame[frame["submission_id"] == selected_submission_id].iloc[0]

            details_left, details_right = st.columns(2)
            with details_left:
                st.markdown("**Submission detail**")
                st.write(f"Task: `{selected_row['external_ref']}`")
                st.write(f"Contractor: {selected_row['contractor_name']} ({selected_row['tier']})")
                st.write(f"Customer: {selected_row['customer']}")
                st.write(f"Environment: {selected_row['environment']}")
                st.write(f"Difficulty: {selected_row['difficulty']}")
            with details_right:
                st.markdown("**Signals**")
                st.write(f"Contractor self-score: {selected_row['contractor_score']:.1f}")
                st.write(f"Confidence: {selected_row['confidence'] * 100:.0f}%")
                st.write(f"Auto flags: {int(selected_row['auto_flags'])}")
                st.write(f"Risk score: {selected_row['risk_score']:.1f}")
                st.write(f"Base payout: ${selected_row['base_rate_usd']:.2f}")

            with st.form("qa_review_form", clear_on_submit=True):
                st.markdown("**Record QA decision**")
                form_columns = st.columns(3)
                qa_reviewer = form_columns[0].selectbox("QA reviewer", ["Riya", "Marcus", "Leah", "Noah"])
                verdict = form_columns[1].selectbox("Verdict", ["pass", "fail"])
                dispute_status = form_columns[2].selectbox("Dispute status", ["none", "resolved", "open"])

                qa_score = st.slider("QA score", min_value=50.0, max_value=100.0, value=88.0, step=0.5)
                issue_type = st.text_input("Issue type", value="No issue")
                notes = st.text_area(
                    "Notes",
                    value="Reviewed against current rubric and ready for payout processing.",
                    height=110,
                )
                adjustment_dollars = st.number_input(
                    "Payout adjustment ($)",
                    min_value=-50.0,
                    max_value=25.0,
                    value=0.0,
                    step=1.0,
                    help="Negative values reduce payout after QA correction; positive values reward high-quality work.",
                )
                qa_minutes = st.number_input("QA minutes spent", min_value=1, max_value=60, value=8, step=1)

                submitted = st.form_submit_button("Save QA review", use_container_width=True)
                if submitted:
                    record_qa_review(
                        submission_id=int(selected_submission_id),
                        qa_reviewer=qa_reviewer,
                        reviewed_at=datetime.now().replace(microsecond=0).isoformat(),
                        qa_score=float(qa_score),
                        verdict=verdict,
                        issue_type=issue_type.strip() or "No issue",
                        notes=notes.strip() or "No notes provided.",
                        payout_delta_cents=int(round(adjustment_dollars * 100)),
                        dispute_status=dispute_status,
                        qa_minutes=int(qa_minutes),
                    )
                    refresh_data()
                    st.success("QA review saved. Queue and payouts have been recalculated.")
                    st.rerun()

with contractors_tab:
    st.subheader("Contractor quality scorecards")
    st.dataframe(contractor_rollup, use_container_width=True, hide_index=True)

    contractor_options = {
        f"{row.contractor_name} · {row.tier} · {int(row.qa_pass_rate)}% QA pass": int(row.contractor_id)
        for row in contractor_rollup.itertuples()
    }

    if contractor_options:
        selected_contractor_label = st.selectbox("Inspect contractor", options=list(contractor_options))
        selected_contractor_id = contractor_options[selected_contractor_label]
        selected_summary = contractor_rollup[
            contractor_rollup["contractor_id"] == selected_contractor_id
        ].iloc[0]
        history = build_contractor_history(frame, selected_contractor_id)

        score_columns = st.columns(5)
        score_columns[0].metric("Tasks", int(selected_summary["tasks_completed"]))
        score_columns[1].metric("Pending QA", int(selected_summary["pending_reviews"]))
        score_columns[2].metric("Open disputes", int(selected_summary["open_disputes"]))
        score_columns[3].metric("QA pass rate", f"{selected_summary['qa_pass_rate']:.0f}%")
        score_columns[4].metric("Avg turnaround", f"{selected_summary['avg_turnaround_min']:.0f} min")

        if not history.empty:
            trend_source = frame[frame["contractor_id"] == selected_contractor_id].copy()
            trend_source = trend_source.sort_values("submitted_at")
            trend_chart = px.line(
                trend_source,
                x="submitted_at",
                y=["contractor_score", "qa_score"],
                markers=True,
                title="Contractor score vs QA score over time",
            )
            trend_chart.update_layout(margin=dict(l=10, r=10, t=50, b=10), legend_title="")
            st.plotly_chart(trend_chart, use_container_width=True)
            st.dataframe(history, use_container_width=True, hide_index=True)

with payouts_tab:
    st.subheader("Automated payout run")

    default_start, default_end = current_week_window()
    payout_columns = st.columns(2)
    start_date = payout_columns[0].date_input("Window start", value=default_start.date())
    end_date = payout_columns[1].date_input("Window end", value=default_end.date())

    payout_start = datetime.combine(start_date, time.min)
    payout_end = datetime.combine(end_date, time.max)
    payout_ledger = build_payout_ledger(frame, payout_start, payout_end)

    if payout_ledger.empty:
        st.info("No submissions fall inside this payout window.")
    else:
        summary_columns = st.columns(4)
        summary_columns[0].metric("Contractors paid", int(payout_ledger["contractor_id"].nunique()))
        summary_columns[1].metric("Gross payout", format_currency(payout_ledger["base_earnings_usd"].sum()))
        summary_columns[2].metric("Adjustments", format_currency(payout_ledger["qa_adjustments_usd"].sum()))
        summary_columns[3].metric("Final payout", format_currency(payout_ledger["final_payout_usd"].sum()))

        st.dataframe(payout_ledger, use_container_width=True, hide_index=True)
        st.download_button(
            "Download payout CSV",
            data=payout_ledger.to_csv(index=False).encode("utf-8"),
            file_name=f"fleet_payout_run_{start_date}_{end_date}.csv",
            mime="text/csv",
            use_container_width=True,
        )

with notes_tab:
    st.subheader("How this maps to Fleet AI's ask")
    st.markdown(
        """
        **What Fleet AI says publicly**

        Fleet AI says it builds training gyms for agents and pairs them with human supervision inside
        high-fidelity simulated environments. That makes human QA throughput and payout accuracy central
        operational systems, not back-office nice-to-haves.

        **What this proof-of-work demonstrates**

        - one source of truth for task throughput, QA review, and payout decisions
        - a queue that prioritizes risk instead of simple FIFO review
        - contractor scorecards that highlight who is reliable, who needs calibration, and who is creating disputes
        - a payout ledger that turns QA outcomes into something finance can actually send

        **Reasonable assumptions**

        - the dashboard uses seeded demo data because no real schema or exports were provided
        - payout logic is intentionally transparent and editable so founders can critique the policy quickly
        - the fastest proof-of-work format is Streamlit, because it is easy for a founder to run locally and inspect
        """
    )

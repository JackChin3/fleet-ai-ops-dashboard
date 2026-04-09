# Fleet AI Contractor QA & Payout Dashboard

A lightweight proof-of-work internal tool for the `MTS Operations Generalist` role at Fleet AI.

The app models the specific operational bottleneck described in the prompt:

- contractors complete eval tasks inside simulated SaaS environments
- a human QA layer audits a subset of those submissions
- contractor payouts depend on both throughput and quality
- disputes and QA failures create payout friction and ops overhead

This project turns that workflow into one working dashboard with seeded demo data, a live QA queue, and automated payout calculations.

## Why this fits Fleet AI

Fleet AI describes itself as an applied AI company building training gyms for agents, where humans provide supervision inside high-fidelity simulated environments:

- [Fleet About](https://app.fleetai.com/about)
- [Fleet Notes / Home](https://app.fleetai.com/notes)

That makes contractor QA and payout operations a natural internal tooling surface:

- QA needs a fast way to prioritize risky submissions
- operations needs a consistent payout ledger with bonuses, penalties, and holdbacks
- leadership needs visibility into quality drift before eval throughput breaks down

## What the demo includes

- **Overview dashboard** with queue health, dispute exposure, payout liability, and quality charts
- **QA Queue** with risk-prioritized work and a form to record new QA decisions
- **Contractor Scorecards** to inspect pass rates, turnaround time, disputes, and audit gaps
- **Payout Run** with automated weekly payout logic and CSV export
- **Design Notes** explaining how the workflow maps to Fleet AI's HITL ops problem

## Assumptions baked into the demo

- each contractor submission belongs to one eval task
- each submission can have one latest QA decision
- payout is driven by:
  - base task rate
  - quality bonus for strong QA performance
  - speed bonus for high-quality fast turnaround
  - QA adjustment for failed or corrected work
  - holdback for open disputes
- seeded data is deterministic so the dashboard is stable for demos

## Run locally

```bash
/opt/homebrew/bin/python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

If your default `python3` points to Anaconda and throws a `numpy` import error, use the local virtualenv above instead of the global interpreter.

## Fastest live deploy

For the lowest-lift launch, use **Streamlit Community Cloud**:

1. Push this repo to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io/).
3. Click `Create app`.
4. Select:
   - repository: this repo
   - branch: `main`
   - file path: `app.py`
5. In `Advanced settings`, choose Python `3.12`.
6. Pick a clean subdomain and deploy.

Community Cloud is the easiest option, but apps without traffic for 12 hours can hibernate, so use the Loom as the primary artifact and the live app as a secondary sandbox.

## Alternative deploy

If you want a more stable always-on link, this repo also includes [`render.yaml`](/Users/jack/Documents/fleet-ai/render.yaml) for a quick Render deployment on a paid `Starter` service.

## File layout

- `app.py` - Streamlit UI
- `fleet_ops_dashboard/db.py` - SQLite schema and write operations
- `fleet_ops_dashboard/seed.py` - deterministic demo dataset
- `fleet_ops_dashboard/logic.py` - queue, scorecard, and payout calculations

## Good follow-up enhancements

- import real contractor work from CSV or Airtable
- track multiple QA passes or calibration rounds per submission
- add SLA alerts for overdue audits
- add role-based views for founders, ops, and QA leads
- connect payouts to Stripe, Deel, or payroll exports

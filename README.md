# MERP – ERP for a metal manufacturing company

Streamlit dashboard + Neon (PostgreSQL).

## Workflow modelled
`Job` → many `Tasks` → each task goes to a `Department` → `Operators` use `Raw materials`
within a `Time frame` (start / due date).

## Roles
| Role | Can do |
|---|---|
| admin | everything: employees, departments, materials, jobs/tasks |
| supervisor | create jobs/tasks, assign operators, manage materials, overview |
| operator | sees only tasks assigned to them + unassigned tasks in their department (can claim); start / block / complete |

Completing a task records the material actually used and deducts it from stock.
A job's status is derived automatically from its tasks.

## Setup
```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # paste your Neon URL
streamlit run app.py
```
Tables are created automatically on first start (`merp/schema.sql`).
On first run you'll be asked to create the admin account.
Alternatively set the `DATABASE_URL` environment variable. On Streamlit Community Cloud, put the
same `[database]` block in the app's Secrets.

## Layout
- `app.py` – login + role-based navigation
- `merp/` – `db.py` (connection), `auth.py`, `services.py` (business logic), `schema.sql`
- `views/` – one file per page

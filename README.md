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

## Accounts (admin only)
The **Accounts** page (menu: Reference > Accounts) gives the admin the same account options as the admin in NestoCAM:
- a table of every account: role, department, status (Active / Switched off / Locked / Must choose a new password), assigned tasks, created, last sign-in;
- **switch an account off / activate it** (a switched-off account cannot sign in and is signed out on every device; you cannot switch yourself off);
- **unlock** an account that was locked after 5 wrong passwords (it unlocks by itself after 10 minutes anyway);
- **set a new password**: the person must choose their own at the next sign-in (passwords are stored only as bcrypt hashes, nobody can read them);
- **change name, role and department** (not your own role, so there is always an admin);
- **delete an account** after a second question (task assignments go with it; not your own account).

In Setups > Employees an employee has only the full name, role and department (plus the initial password when the person is added); every later password change, switching off, unlocking and deleting is on the Accounts page only.

Unlike NestoCAM, nobody registers on their own in MERP (the admin adds people in Setups > Employees), so there is no approval step, e-mail or G-code switch.
Sign-in now also records the last sign-in and locks an account for 10 minutes after 5 wrong passwords. New columns on `employees` (`must_change`,
`failed_attempts`, `locked_until`, `last_login`) are added automatically at the next start.

## Shop layout
The **Shop layout** tab (menu: Work; every role can open it) shows the plan of the fabrication shop: drawing MMF-SSL rev. A (2025-07-31), scale 1/16" = 1'-0",
36" x 24" sheet. It is the vector drawing (`assets/shop_layout.svg`, converted from the PDF with `pdftocairo` and slimmed down; text and lines are
kept exactly), so it stays sharp at any zoom. Drag to move, scroll or pinch to zoom, the buttons or a double-click fit it to the screen.
The machines on this plan are old and will be replaced; the plan to come is to put the real machines and the stored material on it, so that
people can find where something is. Nothing is stored in the database for the layout yet.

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
- `views/` – one file per page (`accounts.py`: the admin's account control; `shop_layout.py`: the shop plan)

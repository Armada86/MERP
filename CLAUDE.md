# MERP: working notes for Claude

MERP is a Streamlit + PostgreSQL (Neon) app for a metal fabricator. It is used on phones and PCs on the shop floor. It is deployed on Streamlit Community Cloud from `main`. The repo is **public**: never commit secrets, real data or log files.

## How we work here

- **Branch:** develop on the branch the session names. Never push to `main` directly.
- **No PR without a yes.** Finish the work, push the branch, report in plain language, then ask "Do you want me to open the PR and merge it?". When the user says yes: open the PR, wait for the GitHub checks to pass, squash-merge, then tell the user what to look for after the redeploy.
- **Plain language.** The user is not a programmer. Say what changed on screen and what to check; give file names only where they help.
- **Say what was not tested.** Nothing was ever run on Community Cloud itself or on the user's phone, so say so. If a bug can't be reproduced, ask for the error text or a screenshot instead of guessing.
- **Tests to run before pushing**
  - Small, contained change (one page, one label, wording, layout): run the tests of that part plus a browser check. GitHub runs the full suite on the PR before the merge.
  - Risky change: run the **full suite** first. That means migrations or schema, sign-in or roles, stock, lots and counting, anything shared by many pages, and anything that touches `db.py`.
  - If unsure, run everything.
- **A bug fix gets a test** that fails without the fix (check it by stashing the fix).
- **Back up the database before a deploy that has a migration**, and say so when one is added.

## Commands

```
ruff check app.py merp screens views tests tools
export TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/merp_test   # the database name must end in _test
python -m pytest -q                                   # about 5 minutes
streamlit run app.py                                  # needs DATABASE_URL or .streamlit/secrets.toml
```

In a sandbox without Postgres, start a local cluster on another port and point `TEST_DATABASE_URL` at it. Streamlit does not hot-reload imported `merp/*.py` and `screens/*.py` modules: restart the app after editing them.

## Where things are

- `app.py` navigation, sign-in gate, live refresh. `views/` the pages. `screens/` what draws and is shared by several pages (`drawings_ui.py`, `ui.py` (also `styles.py`, `gauges.py`, `markup.py`, re-exported as `ui.<name>`), `items_ui.py`, `item_dialogs.py`, `task_items_ui.py`, `lots_ui.py`, `label_ui.py`, `label_book_ui.py`, `reopen_ui.py`, `stock_ui.py`, `catalog_ui.py`, `shop_layout_ui.py`). `merp/` the logic, which never imports `screens/` (a test checks it). Pages do not write SQL (a test checks it): reads are functions in `merp/queries/` (one module per topic, read-only), saves are guarded functions in `services.py`, `people.py`, `steps.py` and the like: `services.py` (jobs, tasks, the clock, labels; it re-exports `stock.py` and `lots.py`), `items.py` (parts, assemblies, recipes, the tree; it re-exports `item_counts.py`, the counting), `steps.py` (manufacturing steps), `skid.py` and `labels.py` (labels), `auth.py`, `permissions.py` (who may do what, checked in the logic layer), `backup.py` (the backup file and the restore), `audit.py`, `live.py`, `db.py`.
- `merp/schema.sql` is the baseline. Every later schema change is a **new numbered file** in `merp/migrations/` (never edit one that has run). Migrations run once, in order, at start-up.
- `README.md` documents every feature. Update it in the same change.
- The `*.skill` files are packaged copies of the user's skills (`app-security`, `streamlit-ui`, `app-testing`, `app-data-integrity`). Use those skills for security, UI, testing and data-integrity work.

## Rules this app depends on

- **Stock is a ledger.** Never edit a quantity: add a row. Undo adds a cancelling row. A material's stock equals the sum of its rows. The same holds for lots and for made parts (`item_movements`).
- **Quantities of a part are per one parent** in the tree; the totals are calculated.
- **A piece counted at a non-final step of its route** is "through its step", and only the last step makes it "made" and puts it in stock.
- **Full part code** is `part-scope-job` (for example `P001-01-24-003`), calculated when shown, so it follows a renumbered scope or job.
- **Voiding a label** keeps it in the list (a barcode may already be on a skid); reopening or deleting a task asks what to do with its parts and labels.
- **Dialogs:** opening one holds the live refresh (`live.hold`), and a dialog that shows a result after saving must keep the hold. Releasing it closes the dialog a few seconds later.
- **Streamlit:** buttons act through callbacks; a fragment does not read the database per click; `st.html` removes inline SVG; `NaN` counts as true; a widget key must be unique.
- **Permissions are checked twice:** the page hides the button and the function refuses (`@permissions.guard("action")`, rules in `merp/permissions.py`). A new destructive or setup function gets a guard and a line in `tests/test_permissions.py`; a new page query goes in `merp/queries/`, not in the page. What cannot be undone asks for typed confirmation (`ui.confirm(..., type_to_confirm=...)`).
- **Time zone** is Toronto; "today" means Toronto's today.
- **Sign-in:** the session token lives in a cookie and in browser storage, because Community Cloud hides cookies from the app. The database keeps only its hash.

"""Setup health: what in Setups stops the app from doing its work by itself (generating tasks, routing parts from the drawings, choosing a station and an operator),
in words for the person. Only reads. Each check returns a list of issues; check() runs them all, most serious first.

An issue is {key, severity, title, why, items, area, fix}:
  severity 'blocks' (something the app cannot do until it is fixed), 'check' (it works but gives a worse result, or a number looks wrong), 'info' (good to know).
  items are the names the issue is about; area is the Setups section where it is fixed (None: not in Setups); fix says what to do there."""
import logging

import pandas as pd

from merp import backup, db, generate, services, shop_plan, steps, util
from merp.queries import drawings as drawing_q
from merp.util import nn

log = logging.getLogger(__name__)

BLOCKS, CHECK, INFO = "blocks", "check", "info"
ORDER = {BLOCKS: 0, CHECK: 1, INFO: 2}
LABEL = {BLOCKS: "Blocks work", CHECK: "Check", INFO: "Good to know"}


DATABASE_WARN_MB = 750          # Health speaks up from this size on


def _issue(key: str, severity: str, title: str, why: str, items: list[str], area: str | None, fix: str) -> dict:
    return {"key": key, "severity": severity, "title": title, "why": why, "items": items, "area": area, "fix": fix}


def _step_label(letter, name) -> str:
    return f"{letter} · {name}"


# ---------------------------------------------------------------- steps
def steps_without_department() -> list[dict]:
    sdf = steps.steps_df()
    bad = sdf[sdf["department_id"].isna()]
    if bad.empty:
        return []
    return [_issue("step_no_department", BLOCKS, "Steps with no department",
                   "The task generator cannot make tasks for a step that has no department, and it refuses to create any task while one of the steps it needs is in this list.",
                   [_step_label(r.letter, r.name) for r in bad.itertuples()], "Steps",
                   "Open each step and choose its department, or put it at a station in Assignment.")]


def steps_without_role() -> list[dict]:
    out = []
    for role, word in steps.ROLES.items():
        live, any_ = steps.role_letter(role), steps.role_letter(role, False)
        if live:
            continue
        what = {"roll": "parts with a large bend get no rolling step when you read the drawings",
                "brake": "parts with a tight bend get no press brake step when you read the drawings",
                "assembly": "assemblies and sub-assemblies get no route and no fitting task"}[role]
        if any_:
            out.append(_issue(f"role_{role}_off", CHECK, f"The {word} step is switched off", f"Read drawings and Generate tasks cannot use it, so {what}.",
                              [any_], "Steps", f"Switch the step {any_} on again, or choose {word} on another step."))
        else:
            out.append(_issue(f"role_{role}_none", CHECK, f"No step is marked as {word}", f"{what[0].upper() + what[1:]}.", [], "Steps",
                              f"Open the step that is {word.lower()} and choose {word} under Used for."))
    return out


def rules_on_switched_off_steps() -> list[dict]:
    d = db.df_fresh("SELECT r.material, r.thickness, r.step FROM step_rules r JOIN process_steps s ON s.letter = r.step WHERE NOT s.active ORDER BY r.id")
    if d.empty:
        return []
    return [_issue("rule_step_off", BLOCKS, "Cutting rules that point at a switched-off step",
                   "A part that matches such a rule cannot get its route, because a switched-off step cannot be added to a route.",
                   [f"{nn(r.material) or 'any material'} {nn(r.thickness) or ''} → {r.step}".replace("  ", " ") for r in d.itertuples()], "Materials",
                   "Choose another cutting step in the material, or switch the step on again in Steps.")]


# ---------------------------------------------------------------- materials and cutting rules
def materials_for_drawings() -> list[dict]:
    """Sheets are matched with a drawing by substrate and thickness, and the cutting step comes from the material's cutting rule."""
    d = db.df_fresh("SELECT m.id, m.name, m.substrate_id, ms.name AS substrate, m.thickness FROM raw_materials m LEFT JOIN material_substrates ms ON ms.id = m.substrate_id "
                    "WHERE m.active AND (m.substrate_id IS NOT NULL OR m.thickness IS NOT NULL) ORDER BY m.name")
    if d.empty:
        return []
    rules = generate.rules_df()
    out, partial, no_rule = [], [], []
    for r in d.itertuples():
        if pd.isna(r.substrate_id) or pd.isna(r.thickness):
            partial.append(f"{r.name} (no {'substrate' if pd.isna(r.substrate_id) else 'thickness'})")
        elif generate.material_rule(r.name, rules) is None and generate.rules_of(r.name, rules).empty:
            no_rule.append(r.name)
    if partial:
        out.append(_issue("material_incomplete", CHECK, "Materials that cannot be matched with a drawing",
                          "A drawing is matched with a sheet by its substrate and its thickness, so a material that has only one of them is never found.", partial, "Materials",
                          "Open the material and fill in both."))
    if no_rule:
        out.append(_issue("material_no_rule", CHECK, "Materials with no cutting rule",
                          "Parts that match these materials get no cutting step, so Read drawings gives them no route and Generate tasks leaves them out.", no_rule, "Materials",
                          "Open the material and choose the step where its parts start, for example laser or water jet."))
    return out


def ambiguous_materials() -> list[dict]:
    """Two materials with the same substrate and thickness but different cutting steps: the drawing matches both and the first with a rule wins."""
    mats, rules = generate.sheet_materials(), generate.rules_df()
    if mats.empty:
        return []
    groups: dict[tuple, list] = {}
    for r in mats.itertuples():
        groups.setdefault((generate._norm(r.substrate), round(float(r.inches), 3)), []).append(r)
    out = []
    for g in groups.values():
        found = {}
        for r in g:
            rule = generate.material_rule(r.name, rules)
            if rule is not None:
                found[r.name] = rule["step"]
        if len(set(found.values())) > 1:
            out.append(f"{g[0].substrate} {float(g[0].inches):g} in: " + ", ".join(f"{n} → {s}" for n, s in found.items()))
    return [_issue("material_conflict", CHECK, "Materials that disagree about the cutting step",
                   "These have the same substrate and thickness but a different cutting step, so a drawing matches all of them and the first one found decides.", out, "Materials",
                   "Give them the same step, or make one of them inactive.")] if out else []


def rules_in_no_material() -> list[dict]:
    names = db.df_fresh("SELECT name FROM raw_materials WHERE active")["name"].tolist()
    d = generate.rules_outside(names)
    if d.empty:
        return []
    return [_issue("rule_loose", INFO, "Cutting rules that are in no material",
                   "They still work, but they are not under a material in Setups > Materials, so they are easy to forget.",
                   [f"{nn(r.material) or 'any material'} {nn(r.thickness) or ''} → {r.step}".replace("  ", " ") for r in d.itertuples()], "Materials",
                   "Add a material with the same name and the rule moves inside it.")]


def stock_not_matching_history() -> list[dict]:
    bad = services.stock_mismatches()
    if bad.empty:
        return []
    return [_issue("stock_mismatch", CHECK, "Stock that does not match its history",
                   "The number was changed outside MERP, so it no longer equals the sum of the stock history.",
                   [f"{r.name} (stock {float(r.stock_qty):g}, history {float(r.ledger_qty):g})" for r in bad.itertuples()], "Materials",
                   "Open the material and adjust its stock with a reason to bring them together.")]


# ---------------------------------------------------------------- people, departments and stations
def departments_without_people() -> list[dict]:
    sdf = steps.steps_df()
    out = []
    for dept_id, g in sdf.dropna(subset=["department_id"]).groupby("department_id"):
        if not generate.department_operators(int(dept_id)):
            out.append(f"{g.iloc[0]['department']} (steps {', '.join(g['letter'])})")
    return [_issue("dept_no_people", CHECK, "Departments with steps but nobody in them",
                   "Generated tasks of these departments are left with no operator.", out, "Employees",
                   "Open an employee and add the department under Departments.")] if out else []


def people_without_department() -> list[dict]:
    d = db.df_fresh("SELECT e.full_name FROM employees e WHERE e.active AND e.shop_floor AND NOT EXISTS (SELECT 1 FROM employee_departments ed WHERE ed.employee_id = e.id) ORDER BY e.full_name")
    return [_issue("person_no_department", CHECK, "People on the shop floor with no department",
                   "They are never offered a task and never chosen for one, and My work shows them nothing to claim.", d["full_name"].tolist(), "Employees",
                   "Open the person and choose their department or departments.")] if not d.empty else []


def stations_and_steps() -> list[dict]:
    """The plan: stations linked to a department, and which steps are done at each."""
    links = shop_plan.station_departments(fresh=True)
    if not links:
        return [_issue("no_stations", INFO, "No shape of the plan is a station of a department yet",
                       "Tasks stay on any station and the Overview plan does not colour anything.", [], "Assignment",
                       "Open a department in Assignment and add stations (the shapes drawn in Setups > Stations).")]
    at = steps.station_steps()
    depts = {int(r.id): r.name for r in db.df_fresh("SELECT id, name FROM departments").itertuples()}
    out_idle, out_free = [], []
    for sid, dept_ids in links.items():
        if sid not in at:
            for d in dept_ids:
                out_idle.append(f"{shop_plan.stations(d).get(sid, sid)} ({depts.get(d, '?')})")
    sdf = steps.steps_df().dropna(subset=["department_id"])
    for r in sdf.itertuples():
        mine = [s for s, ds in links.items() if int(r.department_id) in ds]
        if mine and not steps.station_ids(r.letter):
            out_free.append(f"{_step_label(r.letter, r.name)} ({r.department})")
    out = []
    if out_free:
        out.append(_issue("step_no_station", INFO, "Steps that are done at no station",
                          "The department has stations, but these steps are at none of them, so their tasks stay on any station.", out_free, "Assignment",
                          "Open the department and choose the steps of each station."))
    if out_idle:
        out.append(_issue("station_no_steps", INFO, "Stations with no step",
                          "Nothing is put at these stations by the generator.", sorted(out_idle), "Assignment", "Choose the steps of each station."))
    return out


# ---------------------------------------------------------------- open tasks
def open_tasks_without_station_or_operator() -> list[dict]:
    n_st = 0
    for r in db.df_fresh("SELECT step, department_id, COUNT(*) AS n FROM tasks WHERE status <> 'completed' AND step IS NOT NULL AND station_id IS NULL GROUP BY step, department_id").itertuples():
        if generate.station_candidates(r.step, None if pd.isna(r.department_id) else int(r.department_id)):
            n_st += int(r.n)
    n_op = 0
    for r in db.df_fresh("SELECT department_id, COUNT(*) AS n FROM tasks t WHERE status <> 'completed' AND department_id IS NOT NULL "
                         "AND NOT EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id) GROUP BY department_id").itertuples():
        if generate.department_operators(int(r.department_id)):
            n_op += int(r.n)
    out = []
    for key, n, title, why in (("tasks_no_station", n_st, "Open tasks with no station", "Their step is done at a station, but the task is on any station."),
                               ("tasks_no_operator", n_op, "Open tasks with nobody assigned", "Their department has people, but nobody is assigned to the task.")):
        if n:
            out.append(_issue(key, INFO, title, why, [f"{n} task{'s' if n != 1 else ''}"], None,
                              "On the job page open the scope's list, press Generate tasks and then Choose the station and the operator."))
    return out


# ---------------------------------------------------------------- the backup
def backup_is_old() -> list[dict]:
    last = backup.last_download()
    if last is not None and str(last) != "NaT":
        days = (util.today() - util.local(last).date()).days
        if days <= backup.STALE_DAYS:
            return []
        when = f"Last backup: {util.local(last):%b %d, %Y} ({days} days ago)"
    else:
        when = "No backup has been made in the app yet"
    return [_issue("backup_old", CHECK, f"No backup in the last {backup.STALE_DAYS} days",
                   "If the database is lost or something is deleted for good, a recent backup is the way back. The database host's own history is the first way, "
                   "and the file is the second.", [when], "Backup", "Open Backup and press Prepare a backup, then download the file and keep it somewhere private.")]


def database_is_filling_up() -> list[dict]:
    space = drawing_q.drawings_space().iloc[0]
    if int(space["database_bytes"]) < DATABASE_WARN_MB * 1048576:
        return []
    return [_issue("database_full", CHECK, "The database is getting full",
                   "Neon's free plan holds 1 GB per project; when it is full nothing more can be saved. Drawing files are the part that grows fastest.",
                   [f"{int(space['database_bytes']) / 1048576:.0f} MB used, {int(space['bytes']) / 1048576:.0f} MB of it drawings ({int(space['files'])} files)"],
                   None, "Delete drawings that are no longer needed (replaced files first), or move to a larger database plan.")]


CHECKS = [database_is_filling_up, backup_is_old, steps_without_department, steps_without_role, rules_on_switched_off_steps, materials_for_drawings, ambiguous_materials, rules_in_no_material,
          stock_not_matching_history, departments_without_people, people_without_department, stations_and_steps, open_tasks_without_station_or_operator]


def check() -> list[dict]:
    """Every issue found, most serious first. A check that fails does not hide the others: it shows up as one issue of its own."""
    out: list[dict] = []
    for fn in CHECKS:
        try:
            out += fn()
        except Exception:                                                  # (one broken check must not take the whole page down)
            log.exception("setup health check %s failed", fn.__name__)
            out.append(_issue(f"failed_{fn.__name__}", CHECK, "A check could not run", f"The check '{fn.__name__.replace('_', ' ')}' failed. The others ran.", [], None,
                              "Tell the person who looks after the app."))
    return sorted(out, key=lambda i: ORDER[i["severity"]])


def counts(issues: list[dict]) -> dict[str, int]:
    return {s: sum(1 for i in issues if i["severity"] == s) for s in ORDER}

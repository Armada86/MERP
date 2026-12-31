"""The Audit log page."""
from merp import db


def action_names():
    """The kinds of action found in the audit log."""
    return db.df("SELECT DISTINCT action FROM audit_log ORDER BY action")


def actor_names():
    """The names of the people found in the audit log."""
    return db.df("SELECT DISTINCT actor_name FROM audit_log WHERE actor_name <> '' ORDER BY actor_name")



def entries(action, actor_name, days, limit):
    """The newest entries, most recent first. action, actor_name and days are optional filters (None = everything); days counts back from now."""
    return db.df(f"""
    SELECT at, actor_name, action, entity, entity_id, detail FROM audit_log
    WHERE (CAST(:a AS text) IS NULL OR action = :a) AND (CAST(:w AS text) IS NULL OR actor_name = :w)
      AND (CAST(:d AS int) IS NULL OR at > now() - make_interval(days => CAST(:d AS int)))
    ORDER BY at DESC, id DESC LIMIT {int(limit)}""", a=action, w=actor_name, d=days)

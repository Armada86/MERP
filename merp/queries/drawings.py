"""The drawing files of the scopes: which there are, and one file's contents. Read only."""
from merp import db


def drawings_of_scope(scope_id):
    """The files of a scope without their contents: the current ones by name first, then the replaced ones, newest first."""
    return db.df_fresh("""
        SELECT d.id, d.name, d.size, d.uploaded_at, e.full_name AS uploaded_by, d.replaced_at
        FROM drawings d LEFT JOIN employees e ON e.id = d.uploaded_by WHERE d.scope_id = :s
        ORDER BY (d.replaced_at IS NOT NULL), CASE WHEN d.replaced_at IS NULL THEN lower(d.name) END, d.replaced_at DESC, d.id DESC""", s=scope_id)


def drawing_counts(scope_ids):
    """How many current drawings each of these scopes has (a scope with none has no row)."""
    return db.df("SELECT scope_id, COUNT(*)::int AS n FROM drawings WHERE scope_id = ANY(:ids) AND replaced_at IS NULL GROUP BY scope_id",
                 ids=[int(s) for s in scope_ids])


def scopes_of_job_with_drawings(job_id):
    return db.df("""
        SELECT sc.id, sc.number, sc.title, COUNT(d.id)::int AS n FROM scopes sc JOIN drawings d ON d.scope_id = sc.id AND d.replaced_at IS NULL
        WHERE sc.job_id = :j GROUP BY sc.id ORDER BY sc.sequence""", j=job_id)


def drawing_file(drawing_id):
    """One file with its contents (never cached: files are large)."""
    return db.df_fresh("SELECT name, data FROM drawings WHERE id = :i", i=drawing_id)


def drawings_space():
    """How many files are kept (replaced ones too), how large they are together, and how large the whole database is."""
    return db.df_fresh("""SELECT COUNT(*)::int AS files, COALESCE(SUM(size), 0)::bigint AS bytes, pg_database_size(current_database())::bigint AS database_bytes
                          FROM drawings""")

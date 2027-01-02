-- The drawing files (PDF) of a scope, kept so they can be opened again and read again without uploading them. A newer file with the same name keeps the
-- older one, marked as replaced. Deleting a scope (or its job) deletes its drawings with it.
CREATE TABLE IF NOT EXISTS drawings (
    id          SERIAL PRIMARY KEY,
    scope_id    INTEGER NOT NULL REFERENCES scopes(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    data        BYTEA NOT NULL,
    uploaded_by INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    replaced_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_drawings_scope ON drawings (scope_id);
-- (a PDF is already compressed: do not spend time compressing it again)
ALTER TABLE drawings ALTER COLUMN data SET STORAGE EXTERNAL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = 'drawings'::regclass) THEN
        CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON drawings FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version();
    END IF;
END $$;

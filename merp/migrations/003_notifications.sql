-- In-app notifications for administrators and supervisors (blocked or late tasks, low stock, somebody left on the clock), and who has read them.
CREATE TABLE IF NOT EXISTS notifications (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind        TEXT NOT NULL CHECK (kind IN ('blocked', 'late', 'low_stock', 'negative_stock', 'long_run')),
    title       TEXT NOT NULL,
    body        TEXT,
    job_id      INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
    task_id     INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    material_id INTEGER REFERENCES raw_materials(id) ON DELETE CASCADE,
    dedupe_key  TEXT UNIQUE                                  -- the same event is told once (a late task, a long run)
);
CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications (created_at DESC);
CREATE TABLE IF NOT EXISTS notification_reads (
    notification_id BIGINT  NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    employee_id     INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    PRIMARY KEY (notification_id, employee_id)
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = 'notifications'::regclass) THEN
        CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON notifications FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version();
    END IF;
END $$;

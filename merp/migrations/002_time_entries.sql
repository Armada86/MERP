-- Per-person time: who was on the clock of a task, from when to when. A task runs exactly while somebody is on its clock.
CREATE TABLE IF NOT EXISTS time_entries (
    id          BIGSERIAL PRIMARY KEY,
    task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,   -- NULL: an unnamed person (task started from the Jobs page with nobody assigned) or an account that was deleted
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at    TIMESTAMPTZ,                                           -- NULL while on the clock
    CHECK (ended_at IS NULL OR ended_at >= started_at)
);
CREATE INDEX IF NOT EXISTS idx_time_entries_task ON time_entries (task_id);
CREATE INDEX IF NOT EXISTS idx_time_entries_employee ON time_entries (employee_id, started_at DESC);
-- a person is on the clock of one task at a time
CREATE UNIQUE INDEX IF NOT EXISTS uq_time_entries_open_person ON time_entries (employee_id) WHERE ended_at IS NULL AND employee_id IS NOT NULL;

-- Time worked before per-person time existed is kept as it was counted (clock time x people assigned): frozen here, so nothing in the past changes.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS legacy_seconds INTEGER NOT NULL DEFAULT 0;
UPDATE tasks SET legacy_seconds = worked_seconds + COALESCE(ROUND(EXTRACT(EPOCH FROM now() - run_started_at))::int, 0);

-- Tasks running right now: put the assigned people on the clock from this moment (anybody else, or nobody assigned: one unnamed person).
INSERT INTO time_entries (task_id, employee_id, started_at)
SELECT t.id, a.employee_id, now() FROM tasks t JOIN task_assignments a ON a.task_id = t.id WHERE t.run_started_at IS NOT NULL
ON CONFLICT (employee_id) WHERE ended_at IS NULL AND employee_id IS NOT NULL DO NOTHING;
INSERT INTO time_entries (task_id, employee_id, started_at)
SELECT t.id, NULL, now() FROM tasks t
WHERE t.run_started_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM time_entries e WHERE e.task_id = t.id AND e.ended_at IS NULL);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = 'time_entries'::regclass) THEN
        CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON time_entries FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version();
    END IF;
END $$;

-- What was really made, used and scrapped, per task and per part: a ledger like the stock ledger (never edited, a mistake is undone by a new row).
--   made  = good pieces a task produced (counts toward "needed")      used  = pieces a task took from what was made earlier
--   scrap = pieces that were spoiled (not counted as made)            available = made - used, over every task of the scope
-- Rows of a deleted task stay (the pieces exist); rows of a deleted item, scope or job go with it.
CREATE TABLE IF NOT EXISTS item_movements (
    id         BIGSERIAL PRIMARY KEY,
    item_id    INTEGER NOT NULL REFERENCES scope_items(id) ON DELETE CASCADE,
    task_id    INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('made', 'used', 'scrap')),
    qty        INTEGER NOT NULL CHECK (qty <> 0),
    undo_of    BIGINT REFERENCES item_movements(id),
    note       TEXT,
    created_by INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_item_movements_undo ON item_movements (undo_of) WHERE undo_of IS NOT NULL;   -- an entry is undone once
CREATE INDEX IF NOT EXISTS idx_item_movements_item ON item_movements (item_id, kind);
CREATE INDEX IF NOT EXISTS idx_item_movements_task ON item_movements (task_id, item_id);

-- open pages refresh when anyone changes the parts, their recipes, the task lines or the counts (same trigger as the other tables)
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['scope_items', 'item_components', 'task_items', 'item_movements'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

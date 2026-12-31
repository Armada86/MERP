-- Setups > Assignment: the department of a station is chosen there, no longer in the shop layout editor (renamed Stations).
-- station_id is the id of a shape of the plan (text, like tasks.station_id and station_steps.station_id); a shape that is deleted from the plan leaves its row
-- behind and it is ignored. A station belongs to one department.
CREATE TABLE IF NOT EXISTS station_departments (
    station_id    TEXT PRIMARY KEY,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_station_departments_dept ON station_departments (department_id);

-- the links already made in the editor (a shape's "dept") become rows of the table, then the shapes are saved without it
INSERT INTO station_departments (station_id, department_id)
SELECT e->>'id', (e->>'dept')::int
FROM shop_layout l, jsonb_array_elements(l.shapes) e
WHERE l.id = 1 AND e->>'id' IS NOT NULL AND e->>'dept' ~ '^[0-9]+$'
  AND EXISTS (SELECT 1 FROM departments d WHERE d.id = (e->>'dept')::int)
ON CONFLICT DO NOTHING;                              -- (no column named: the key became (station_id, department_id) in 018 and this must still run again)

UPDATE shop_layout SET shapes = COALESCE((SELECT jsonb_agg(e - 'dept' ORDER BY ord) FROM jsonb_array_elements(shapes) WITH ORDINALITY AS t(e, ord)), '[]'::jsonb)
WHERE id = 1 AND position('"dept"' in shapes::text) > 0;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['station_departments'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

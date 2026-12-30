-- Task generator: two more steps (C rolling, K press brake), the department that does each step, and the material of a part (a note, not stock).
INSERT INTO process_steps (letter, name, sequence) VALUES ('C', 'Rolling', 11), ('K', 'Press brake', 12)
ON CONFLICT (letter) DO NOTHING;

ALTER TABLE process_steps ADD COLUMN IF NOT EXISTS department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL;
ALTER TABLE scope_items ADD COLUMN IF NOT EXISTS material TEXT;       -- for example: 316 stainless steel plate 1/8"; parts with the same material and step share one generated task

-- Cutting rules: a part whose material note contains the text starts at this step when its route is empty (for example '3/4' + 'aluminum' -> J).
CREATE TABLE IF NOT EXISTS step_rules (
    id       SERIAL PRIMARY KEY,
    pattern  TEXT NOT NULL CHECK (btrim(pattern) <> ''),
    step     TEXT NOT NULL REFERENCES process_steps(letter),
    position INTEGER NOT NULL DEFAULT 0
);
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['step_rules'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

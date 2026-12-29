-- Manufacturing steps (water jet, laser, machining ...), each one a letter. A part, sub-assembly or assembly has a route: the steps it goes through, in
-- order. A task has one step, and the label made at a task prints that step's letter. Pieces counted at a step that is not the last of the item's
-- route are "through step" (kind 'step'), not "made": made, and so stock, only counts what has been through the whole route.
CREATE TABLE IF NOT EXISTS process_steps (
    letter   TEXT PRIMARY KEY CHECK (letter ~ '^[A-Z]$'),
    name     TEXT NOT NULL,
    sequence INTEGER NOT NULL DEFAULT 0,
    active   BOOLEAN NOT NULL DEFAULT TRUE
);
INSERT INTO process_steps (letter, name, sequence) VALUES
    ('J', 'Water jet', 1), ('L', 'Laser', 2), ('B', 'Beam cut (plasma)', 3), ('R', 'Router', 4), ('M', 'Machining', 5),
    ('F', 'Finishing', 6), ('T', 'Patina', 7), ('P', 'Painting', 8), ('W', 'Welding', 9), ('N', 'Fitting', 10)
ON CONFLICT (letter) DO NOTHING;

CREATE TABLE IF NOT EXISTS item_steps (
    item_id  INTEGER NOT NULL REFERENCES scope_items(id) ON DELETE CASCADE,
    step     TEXT NOT NULL REFERENCES process_steps(letter),
    position INTEGER NOT NULL,
    PRIMARY KEY (item_id, step)
);
CREATE INDEX IF NOT EXISTS idx_item_steps_item ON item_steps (item_id, position);

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS step TEXT REFERENCES process_steps(letter);
ALTER TABLE skids ADD COLUMN IF NOT EXISTS step TEXT REFERENCES process_steps(letter);
ALTER TABLE item_movements ADD COLUMN IF NOT EXISTS step TEXT REFERENCES process_steps(letter);      -- the step of the task when the pieces were counted

ALTER TABLE item_movements DROP CONSTRAINT IF EXISTS item_movements_kind_check;
ALTER TABLE item_movements ADD CONSTRAINT item_movements_kind_check CHECK (kind IN ('made', 'used', 'scrap', 'step'));

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['process_steps', 'item_steps'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

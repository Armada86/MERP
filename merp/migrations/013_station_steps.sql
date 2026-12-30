-- Setups > Assignment: a department has stations (shapes of the shop plan linked to it), and a station is where some steps are done.
-- station_id is the id of a shape of the plan (text, like tasks.station_id); a shape that is deleted from the plan leaves its rows behind, and they are ignored.
CREATE TABLE IF NOT EXISTS station_steps (
    station_id TEXT NOT NULL,
    step       TEXT NOT NULL REFERENCES process_steps(letter) ON UPDATE CASCADE ON DELETE CASCADE,
    PRIMARY KEY (station_id, step)
);
CREATE INDEX IF NOT EXISTS idx_station_steps_step ON station_steps (step);

-- The letter of a step can be changed (Setups > Steps): every table that refers to it follows the new letter.
DO $$
DECLARE c record;
BEGIN
    FOR c IN SELECT conrelid::regclass AS tbl, conname, pg_get_constraintdef(oid) AS def
             FROM pg_constraint
             WHERE contype = 'f' AND confrelid = 'process_steps'::regclass AND confupdtype <> 'c' LOOP
        EXECUTE 'ALTER TABLE ' || c.tbl || ' DROP CONSTRAINT ' || quote_ident(c.conname) || ', ADD CONSTRAINT ' || quote_ident(c.conname)
             || ' ' || c.def || ' ON UPDATE CASCADE';
    END LOOP;
END $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['station_steps'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

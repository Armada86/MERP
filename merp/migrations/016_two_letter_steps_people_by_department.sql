-- 1. A step's letter can be one or two letters (A to Z). The routes, tasks, labels, counts, cutting rules and station links keep following a changed letter
--    (their references already cascade, migrations 010 and 013).
DO $$
DECLARE c text;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'process_steps'::regclass AND contype = 'c' AND position('[A-Z]' in pg_get_constraintdef(oid)) > 0 LOOP
        EXECUTE 'ALTER TABLE process_steps DROP CONSTRAINT ' || quote_ident(c);        -- (no percent signs: the migration runner treats them as placeholders)
    END LOOP;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'process_steps'::regclass AND conname = 'process_steps_letter_check') THEN
        ALTER TABLE process_steps ADD CONSTRAINT process_steps_letter_check CHECK (letter ~ '^[A-Z]{1,2}$');
    END IF;
END $$;

-- 2. People belong to a whole department (Setups > Employees), not to a step at a station: whoever works in a department can do any station or step of it.
--    The per-step choices of migration 015 are not used any more.
DROP TABLE IF EXISTS station_step_employees;

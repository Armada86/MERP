-- A job no longer has a title: it is its job number and its project. Existing titles are deleted (decided with the shop).
-- A scope gets a number that the office types (unique within its job) next to its title (the old "name").
-- Written so that running it again changes nothing.
ALTER TABLE jobs DROP COLUMN IF EXISTS title;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = current_schema() AND table_name = 'scopes' AND column_name = 'name') THEN
        ALTER TABLE scopes RENAME COLUMN name TO title;
    END IF;
END $$;

ALTER TABLE scopes ADD COLUMN IF NOT EXISTS number TEXT;
-- scopes made before this change are numbered 1, 2, 3 ... in the order they were made, per job
UPDATE scopes s SET number = n.rn::text
FROM (SELECT id, row_number() OVER (PARTITION BY job_id ORDER BY sequence, id) AS rn FROM scopes) n
WHERE s.id = n.id AND s.number IS NULL;
ALTER TABLE scopes ALTER COLUMN number SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_scopes_job_number ON scopes (job_id, lower(number));

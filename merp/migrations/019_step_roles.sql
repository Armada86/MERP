-- What a step is for, whatever its letter: the steps that Read drawings and the task generator choose by themselves. A step can have one role and a role belongs to one step:
-- roll (parts with large bends), brake (parts with tight bends), assembly (assemblies and sub-assemblies that have no route). Chosen in Setups > Steps.
ALTER TABLE process_steps ADD COLUMN IF NOT EXISTS role TEXT;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'process_steps'::regclass AND conname = 'process_steps_role_check') THEN
        ALTER TABLE process_steps ADD CONSTRAINT process_steps_role_check CHECK (role IS NULL OR role IN ('roll', 'brake', 'assembly'));
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS idx_process_steps_role ON process_steps (role) WHERE role IS NOT NULL;

-- The steps that exist already: by name first (a step may have been given another letter), then by the old letters C, K and N. Only a role that no step has yet.
UPDATE process_steps SET role = 'roll' WHERE role IS NULL AND NOT EXISTS (SELECT 1 FROM process_steps WHERE role = 'roll')
  AND letter = (SELECT letter FROM process_steps WHERE name ~* 'roll' ORDER BY active DESC, sequence, letter LIMIT 1);
UPDATE process_steps SET role = 'brake' WHERE role IS NULL AND NOT EXISTS (SELECT 1 FROM process_steps WHERE role = 'brake')
  AND letter = (SELECT letter FROM process_steps WHERE name ~* 'brake|bend' ORDER BY active DESC, sequence, letter LIMIT 1);
UPDATE process_steps SET role = 'assembly' WHERE role IS NULL AND NOT EXISTS (SELECT 1 FROM process_steps WHERE role = 'assembly')
  AND letter = (SELECT letter FROM process_steps WHERE name ~* 'fitting|assembl' ORDER BY active DESC, sequence, letter LIMIT 1);
UPDATE process_steps SET role = 'roll' WHERE letter = 'C' AND role IS NULL AND NOT EXISTS (SELECT 1 FROM process_steps WHERE role = 'roll');
UPDATE process_steps SET role = 'brake' WHERE letter = 'K' AND role IS NULL AND NOT EXISTS (SELECT 1 FROM process_steps WHERE role = 'brake');
UPDATE process_steps SET role = 'assembly' WHERE letter = 'N' AND role IS NULL AND NOT EXISTS (SELECT 1 FROM process_steps WHERE role = 'assembly');

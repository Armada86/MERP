-- A material and a thickness (two boxes) instead of one note, on parts and in the cutting rules.
ALTER TABLE scope_items ADD COLUMN IF NOT EXISTS thickness TEXT;
ALTER TABLE step_rules ADD COLUMN IF NOT EXISTS material TEXT;
ALTER TABLE step_rules ADD COLUMN IF NOT EXISTS thickness TEXT;
ALTER TABLE step_rules ALTER COLUMN pattern DROP NOT NULL;                 -- rules made before this change keep their words (they still work)
ALTER TABLE step_rules DROP CONSTRAINT IF EXISTS step_rules_pattern_check;

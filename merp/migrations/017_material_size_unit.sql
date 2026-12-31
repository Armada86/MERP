-- The size of a material (thickness, width, length) is typed in millimeters or in inches, as chosen on the material. Existing materials stay in millimeters.
-- The boxes hold four decimals so that inch sizes such as 1/16 (0.0625) are not rounded.
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS size_unit TEXT NOT NULL DEFAULT 'mm';
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'raw_materials'::regclass AND conname = 'raw_materials_size_unit_check') THEN
        ALTER TABLE raw_materials ADD CONSTRAINT raw_materials_size_unit_check CHECK (size_unit IN ('mm', 'in'));
    END IF;
END $$;
ALTER TABLE raw_materials ALTER COLUMN thickness TYPE NUMERIC(12,4);
ALTER TABLE raw_materials ALTER COLUMN length TYPE NUMERIC(12,4);
ALTER TABLE raw_materials ALTER COLUMN width TYPE NUMERIC(12,4);

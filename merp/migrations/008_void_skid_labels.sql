-- A skid label can be voided: when an administrator reopens the task that made it and chooses not to keep its labels. The label stays in the
-- list (the barcode is already on a skid), marked as voided with who, when and why; a voided label is not offered for printing again.
ALTER TABLE skids ADD COLUMN IF NOT EXISTS voided_at  TIMESTAMPTZ;
ALTER TABLE skids ADD COLUMN IF NOT EXISTS voided_by  INTEGER REFERENCES employees(id) ON DELETE SET NULL;
ALTER TABLE skids ADD COLUMN IF NOT EXISTS void_reason TEXT;

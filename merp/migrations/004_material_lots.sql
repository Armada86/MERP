-- Material lots: one row per delivery received (a crate of 10 sheets, a crate of 100, a single sheet ...), each with its own barcode label.
-- The stock ledger stays the single source of truth: a lot's quantity left is the sum of its ledger rows (stock_movements.lot_id),
-- and a material's stock is still the sum of all its rows. Stock that was counted before lots existed is "unlabelled" until somebody labels it.
CREATE TABLE IF NOT EXISTS material_lots (
    id           BIGSERIAL PRIMARY KEY,
    code         TEXT NOT NULL UNIQUE,                       -- LT000123: what the barcode says
    material_id  INTEGER NOT NULL REFERENCES raw_materials(id) ON DELETE CASCADE,
    qty_received NUMERIC(14,3) NOT NULL CHECK (qty_received > 0),
    supplier     TEXT,
    reference    TEXT,                                       -- delivery note or PO number
    note         TEXT,
    relabel      BOOLEAN NOT NULL DEFAULT FALSE,             -- made from stock that was already counted, not a new delivery
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    received_by  INTEGER REFERENCES employees(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_material_lots_material ON material_lots (material_id, received_at DESC);

ALTER TABLE stock_movements ADD COLUMN IF NOT EXISTS lot_id BIGINT REFERENCES material_lots(id);
CREATE INDEX IF NOT EXISTS idx_stock_movements_lot ON stock_movements (lot_id) WHERE lot_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_stock_movements_task_lot ON stock_movements (task_id) WHERE lot_id IS NOT NULL;

ALTER TABLE stock_movements DROP CONSTRAINT IF EXISTS stock_movements_kind_check;
ALTER TABLE stock_movements ADD CONSTRAINT stock_movements_kind_check
    CHECK (kind IN ('opening', 'receipt', 'issue', 'adjustment', 'task_use', 'task_reopen', 'lot_draw', 'lot_return', 'relabel'));

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = 'material_lots'::regclass) THEN
        CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON material_lots FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version();
    END IF;
END $$;

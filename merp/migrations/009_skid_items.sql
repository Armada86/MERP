-- Which parts, and how many of each, are on a skid label. A task can make several labels (P01-P03 on one, P04-P06 on another), and voiding a label
-- takes back exactly the parts that were on it. Rows are written when a label is made or printed again; labels made before this are read from their text.
CREATE TABLE IF NOT EXISTS skid_items (
    skid_id INTEGER NOT NULL REFERENCES skids(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES scope_items(id) ON DELETE CASCADE,
    qty     INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (skid_id, item_id)
);
CREATE INDEX IF NOT EXISTS idx_skid_items_item ON skid_items(item_id);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = 'skid_items'::regclass) THEN
        CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON skid_items FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version();
    END IF;
END $$;

-- Parts, sub-assemblies and assemblies of a scope, what each one is made of, and what each task makes and uses.
-- Raw material is not here: it stays in task_materials (and the lots), a task turns it into parts.
CREATE TABLE IF NOT EXISTS scope_items (
    id          SERIAL PRIMARY KEY,
    scope_id    INTEGER NOT NULL REFERENCES scopes(id) ON DELETE CASCADE,
    level       TEXT NOT NULL CHECK (level IN ('part', 'subassembly', 'assembly')),
    part_number TEXT NOT NULL,
    description TEXT,
    qty_needed  INTEGER NOT NULL CHECK (qty_needed > 0),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, scope_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_scope_items_number ON scope_items (scope_id, lower(part_number));

-- The recipe: one unit of item_id is made of qty_per units of component_id. Both are in the same scope (the two foreign keys carry scope_id).
-- The level rule (a component is of a lower level than what it goes into) is kept by merp/items.py.
CREATE TABLE IF NOT EXISTS item_components (
    scope_id     INTEGER NOT NULL,
    item_id      INTEGER NOT NULL,
    component_id INTEGER NOT NULL,
    qty_per      INTEGER NOT NULL CHECK (qty_per > 0),
    PRIMARY KEY (item_id, component_id),
    CHECK (item_id <> component_id),
    FOREIGN KEY (item_id, scope_id) REFERENCES scope_items (id, scope_id) ON DELETE CASCADE,
    -- checked when the transaction ends, so that deleting a whole scope or job (which removes the recipes in the same statement) passes,
    -- while deleting one item that a recipe still uses is refused
    FOREIGN KEY (component_id, scope_id) REFERENCES scope_items (id, scope_id) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS idx_item_components_component ON item_components (component_id);

-- What a task makes (output) and uses (input): quantities for the whole task. An item is either used or made by a task, not both.
CREATE TABLE IF NOT EXISTS task_items (
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES scope_items(id) DEFERRABLE INITIALLY DEFERRED,
    role    TEXT NOT NULL CHECK (role IN ('input', 'output')),
    qty     INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (task_id, item_id)
);
CREATE INDEX IF NOT EXISTS idx_task_items_item ON task_items (item_id);

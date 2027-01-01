-- MERP schema (PostgreSQL / Neon). Safe to run repeatedly.

CREATE TABLE IF NOT EXISTS departments (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    active      BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS employees (
    id            SERIAL PRIMARY KEY,
    full_name     TEXT NOT NULL,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'supervisor', 'operator')),
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    active        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE employees ADD COLUMN IF NOT EXISTS employee_no TEXT;
-- Accounts (admin page): sign-in tracking, lock after wrong passwords, and "choose a new password at next sign-in"
ALTER TABLE employees ADD COLUMN IF NOT EXISTS must_change BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE employees ADD COLUMN IF NOT EXISTS failed_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE employees ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ;
ALTER TABLE employees ADD COLUMN IF NOT EXISTS last_login TIMESTAMPTZ;
-- office accounts (managers, administrators who only monitor): not people of the shop floor, so they are not listed as employees or assigned to tasks
ALTER TABLE employees ADD COLUMN IF NOT EXISTS email TEXT NOT NULL DEFAULT '';
ALTER TABLE employees ADD COLUMN IF NOT EXISTS designation TEXT NOT NULL DEFAULT '';
ALTER TABLE employees ADD COLUMN IF NOT EXISTS shop_floor BOOLEAN NOT NULL DEFAULT TRUE;
CREATE UNIQUE INDEX IF NOT EXISTS idx_employees_employee_no ON employees(employee_no);

CREATE TABLE IF NOT EXISTS raw_materials (
    id            SERIAL PRIMARY KEY,
    sku           TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    unit          TEXT NOT NULL DEFAULT 'pcs',
    stock_qty     NUMERIC(14,3) NOT NULL DEFAULT 0,
    reorder_level NUMERIC(14,3) NOT NULL DEFAULT 0,
    active        BOOLEAN NOT NULL DEFAULT TRUE
);

-- ---- material types, categories and substrates (editable lists) ------------------
CREATE TABLE IF NOT EXISTS material_types (
    id SERIAL PRIMARY KEY, name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_material_types_name ON material_types (lower(name));
CREATE TABLE IF NOT EXISTS material_categories (
    id SERIAL PRIMARY KEY, type_id INTEGER NOT NULL REFERENCES material_types(id) ON DELETE CASCADE, name TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_material_categories_name ON material_categories (type_id, lower(name));
CREATE TABLE IF NOT EXISTS material_substrates (
    id SERIAL PRIMARY KEY, category_id INTEGER NOT NULL REFERENCES material_categories(id) ON DELETE CASCADE, name TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_material_substrates_name ON material_substrates (category_id, lower(name));

ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS type_id INTEGER REFERENCES material_types(id);
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS category_id INTEGER REFERENCES material_categories(id);
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS substrate_id INTEGER REFERENCES material_substrates(id);
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS thickness NUMERIC(10,3);
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS length NUMERIC(10,3);
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS width NUMERIC(10,3);
ALTER TABLE raw_materials ALTER COLUMN sku DROP NOT NULL;

-- The starting lists go into a new database only: this file runs at every start, and what was renamed or deleted in Setups must stay so.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM material_types) THEN
        INSERT INTO material_types (name, position) VALUES ('Raw material', 1), ('Part', 2), ('Sub-assembly', 3), ('Assembly', 4);
        INSERT INTO material_categories (type_id, name) SELECT id, 'Sheet' FROM material_types WHERE name = 'Raw material';
        INSERT INTO material_substrates (category_id, name)
        SELECT c.id, s.n FROM material_categories c
        CROSS JOIN (VALUES ('Steel'), ('Aluminum honeycomb'), ('Bronze'), ('Brass'), ('Stainless steel')) AS s(n)
        WHERE c.name = 'Sheet';
    END IF;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'raw_materials' AND column_name = 'level') THEN
        UPDATE raw_materials m SET type_id = t.id FROM material_types t
        WHERE m.type_id IS NULL AND t.name = CASE m.level WHEN 'part' THEN 'Part' WHEN 'sub_assembly' THEN 'Sub-assembly'
                                                        WHEN 'assembly' THEN 'Assembly' ELSE 'Raw material' END;
        UPDATE raw_materials m SET category_id = c.id FROM material_categories c
        WHERE m.category = 'Sheet' AND c.name = 'Sheet' AND c.type_id = m.type_id;
        UPDATE raw_materials m SET substrate_id = su.id FROM material_substrates su
        WHERE m.category_id = su.category_id AND su.name = m.substrate;
        ALTER TABLE raw_materials DROP COLUMN level;
        ALTER TABLE raw_materials DROP COLUMN category;
        ALTER TABLE raw_materials DROP COLUMN substrate;
    END IF;
    UPDATE raw_materials SET type_id = (SELECT id FROM material_types WHERE name = 'Raw material') WHERE type_id IS NULL;
END $$;

CREATE TABLE IF NOT EXISTS jobs (
    id          SERIAL PRIMARY KEY,
    job_number  TEXT UNIQUE,
    title       TEXT NOT NULL,
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'in_progress', 'completed', 'cancelled')),
    priority    TEXT NOT NULL DEFAULT 'normal'
                CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    due_date    DATE,
    created_by  INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A job has many tasks; each task belongs to one department.
CREATE TABLE IF NOT EXISTS tasks (
    id              SERIAL PRIMARY KEY,
    job_id          INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    sequence        INTEGER NOT NULL DEFAULT 1,
    name            TEXT NOT NULL,
    description     TEXT,
    department_id   INTEGER NOT NULL REFERENCES departments(id),
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'in_progress', 'blocked', 'completed')),
    start_date      DATE,                 -- "time frame"
    due_date        DATE,
    estimated_hours NUMERIC(8,2),
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- A scope is a part of a big job; its tasks hang under it. Tasks without a scope stay directly under the job.
CREATE TABLE IF NOT EXISTS scopes (
    id          SERIAL PRIMARY KEY,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    sequence    INTEGER NOT NULL DEFAULT 1,
    name        TEXT NOT NULL,
    description TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_scopes_job ON scopes(job_id);
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS scope_id INTEGER REFERENCES scopes(id) ON DELETE SET NULL;
-- the station (a shape of the shop plan linked to the department) the task is done at; empty = any station of the department
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS station_id TEXT;
CREATE INDEX IF NOT EXISTS idx_tasks_job ON tasks(job_id);
CREATE INDEX IF NOT EXISTS idx_tasks_dept ON tasks(department_id);

-- A task cannot start until every one of its prerequisite tasks (earlier in the same job) is completed.
CREATE TABLE IF NOT EXISTS task_prerequisites (
    task_id         INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    prerequisite_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, prerequisite_id),
    CHECK (task_id <> prerequisite_id)
);

-- Operators assigned to a task (many per task).
CREATE TABLE IF NOT EXISTS task_assignments (
    task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, employee_id)
);

-- Raw material a task needs; qty_used is filled when the task is completed.
CREATE TABLE IF NOT EXISTS task_materials (
    id           SERIAL PRIMARY KEY,
    task_id      INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    material_id  INTEGER NOT NULL REFERENCES raw_materials(id),
    qty_required NUMERIC(14,3) NOT NULL CHECK (qty_required > 0),
    qty_used     NUMERIC(14,3),
    UNIQUE (task_id, material_id)
);

-- ---- v2: task timer, paused status, operator-added materials -------------------
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS worked_seconds INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS run_started_at TIMESTAMPTZ;   -- set while the clock is running
ALTER TABLE task_materials ADD COLUMN IF NOT EXISTS added_by INTEGER REFERENCES employees(id) ON DELETE SET NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'tasks_status_check_v2') THEN
        ALTER TABLE tasks DROP CONSTRAINT IF EXISTS tasks_status_check;
        ALTER TABLE tasks ADD CONSTRAINT tasks_status_check_v2
            CHECK (status IN ('pending', 'in_progress', 'paused', 'blocked', 'completed'));
    END IF;
END $$;

-- Planned rows (added_by NULL) and each operator's own additions are separate rows per task+material.
ALTER TABLE task_materials DROP CONSTRAINT IF EXISTS task_materials_task_id_material_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_task_material_source
    ON task_materials (task_id, material_id, (COALESCE(added_by, 0)));

-- Tasks that were already in progress before the timer existed: start their clock from when they were started.
UPDATE tasks SET run_started_at = COALESCE(started_at, now()) WHERE status = 'in_progress' AND run_started_at IS NULL;

-- ---- v3: remember sign-ins, and a change counter so open pages know when to refresh ----
CREATE TABLE IF NOT EXISTS login_sessions (
    token_hash  TEXT PRIMARY KEY,             -- SHA-256 of the cookie token; the token itself is never stored
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_sessions_employee ON login_sessions(employee_id);

-- who finished a task (printed on the barcode label) and the skids (a pallet of finished parts) that carry a barcode
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS completed_by INTEGER REFERENCES employees(id) ON DELETE SET NULL;
CREATE TABLE IF NOT EXISTS skids (
    id           SERIAL PRIMARY KEY,
    code         TEXT NOT NULL UNIQUE,            -- what the barcode says: SK + 6 digits
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    task_id      INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    part_numbers TEXT NOT NULL DEFAULT '',
    created_by   INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_skids_task ON skids(task_id);

-- the shop layout (Shop layout page): the machines / storage areas as shapes; no row = the original drawing
CREATE TABLE IF NOT EXISTS shop_layout (
    id         INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    shapes     JSONB NOT NULL,
    rev        INTEGER NOT NULL DEFAULT 1,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by INTEGER REFERENCES employees(id) ON DELETE SET NULL
);

-- ---- v4: idle sessions, the audit log and the stock ledger ----
ALTER TABLE login_sessions ADD COLUMN IF NOT EXISTS last_seen TIMESTAMPTZ NOT NULL DEFAULT now();

-- who did what and when (accounts, passwords, stock, deletions, reopened tasks, the shop plan ...); actor_name is kept even if the account is deleted later
CREATE TABLE IF NOT EXISTS audit_log (
    id         BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_id   INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    actor_name TEXT NOT NULL DEFAULT '',
    action     TEXT NOT NULL,
    entity     TEXT NOT NULL DEFAULT '',
    entity_id  TEXT,
    detail     JSONB
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log (at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log (entity, entity_id);

-- every change of raw_materials.stock_qty is one row here (qty is signed): stock_qty always equals the sum of its movements
CREATE TABLE IF NOT EXISTS stock_movements (
    id          BIGSERIAL PRIMARY KEY,
    material_id INTEGER NOT NULL REFERENCES raw_materials(id) ON DELETE CASCADE,
    qty         NUMERIC(14,3) NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('opening', 'receipt', 'issue', 'adjustment', 'task_use', 'task_reopen')),
    task_id     INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    note        TEXT,
    created_by  INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_stock_movements_material ON stock_movements (material_id, created_at DESC);
-- stock that exists before its first movement is written down as an opening balance (runs once per material)
INSERT INTO stock_movements (material_id, qty, kind, note)
SELECT m.id, m.stock_qty, 'opening', 'Stock when the stock ledger started'
FROM raw_materials m
WHERE m.stock_qty <> 0 AND NOT EXISTS (SELECT 1 FROM stock_movements s WHERE s.material_id = m.id);

CREATE TABLE IF NOT EXISTS app_state (
    id      INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    version BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS customers (
    id   SERIAL PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_name ON customers (lower(name));

-- a project belongs to exactly one customer; a customer can have many projects
CREATE TABLE IF NOT EXISTS projects (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    customer_id INT NOT NULL REFERENCES customers(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_name ON projects (lower(name));

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS project_id INT REFERENCES projects(id);

-- carry over the free-text project/customer columns from the first version, then drop them
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'jobs' AND column_name = 'project') THEN
        INSERT INTO customers (name)
            SELECT DISTINCT ON (lower(customer)) customer FROM jobs
            WHERE NULLIF(trim(customer), '') IS NOT NULL ON CONFLICT DO NOTHING;
        INSERT INTO customers (name) SELECT 'Unspecified' WHERE EXISTS (
            SELECT 1 FROM jobs WHERE NULLIF(trim(project), '') IS NOT NULL AND NULLIF(trim(customer), '') IS NULL)
            ON CONFLICT DO NOTHING;
        INSERT INTO projects (name, customer_id)
            SELECT DISTINCT ON (lower(j.project)) j.project,
                   (SELECT c.id FROM customers c WHERE lower(c.name) = lower(COALESCE(NULLIF(trim(j.customer), ''), 'Unspecified')))
            FROM jobs j WHERE NULLIF(trim(j.project), '') IS NOT NULL ON CONFLICT DO NOTHING;
        UPDATE jobs j SET project_id = p.id FROM projects p WHERE lower(p.name) = lower(j.project);
        ALTER TABLE jobs DROP COLUMN project;
        ALTER TABLE jobs DROP COLUMN customer;
    END IF;
END $$;

INSERT INTO app_state (id) VALUES (1) ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION bump_app_version() RETURNS trigger AS $$
BEGIN
    UPDATE app_state SET version = version + 1 WHERE id = 1;
    RETURN NULL;
END $$ LANGUAGE plpgsql;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['departments', 'employees', 'raw_materials', 'customers', 'projects', 'jobs', 'tasks',
                             'task_assignments', 'task_materials', 'shop_layout']
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

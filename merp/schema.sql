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

-- ---- material levels and categories ---------------------------------------------
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS level TEXT NOT NULL DEFAULT 'raw';
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS category TEXT;
ALTER TABLE raw_materials ADD COLUMN IF NOT EXISTS substrate TEXT;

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
CREATE INDEX IF NOT EXISTS idx_tasks_job ON tasks(job_id);
CREATE INDEX IF NOT EXISTS idx_tasks_dept ON tasks(department_id);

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
                             'task_assignments', 'task_materials']
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

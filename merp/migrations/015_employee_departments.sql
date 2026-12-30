-- Employees: a person can work in several departments (Setups > Employees), and each step at a station gets the people who do it, chosen from the people of that
-- department (Setups > Assignment). employees.department_id is no longer used: the departments of a person are the rows of employee_departments.
CREATE TABLE IF NOT EXISTS employee_departments (
    employee_id   INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE,
    PRIMARY KEY (employee_id, department_id)
);
CREATE INDEX IF NOT EXISTS idx_employee_departments_dept ON employee_departments (department_id);

-- everybody keeps the department they had
INSERT INTO employee_departments (employee_id, department_id)
SELECT id, department_id FROM employees WHERE department_id IS NOT NULL
ON CONFLICT DO NOTHING;

-- the people who do a step at a station (a step taken off the station, or a person deleted, takes its rows along; a changed step letter follows)
CREATE TABLE IF NOT EXISTS station_step_employees (
    station_id  TEXT NOT NULL,
    step        TEXT NOT NULL,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    PRIMARY KEY (station_id, step, employee_id),
    FOREIGN KEY (station_id, step) REFERENCES station_steps (station_id, step) ON UPDATE CASCADE ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_station_step_employees_emp ON station_step_employees (employee_id);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['employee_departments', 'station_step_employees'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_bump_version' AND tgrelid = t::regclass) THEN
            EXECUTE 'CREATE TRIGGER trg_bump_version AFTER INSERT OR UPDATE OR DELETE ON ' || quote_ident(t)
                 || ' FOR EACH STATEMENT EXECUTE FUNCTION bump_app_version()';
        END IF;
    END LOOP;
END $$;

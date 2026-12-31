-- Indexes on the columns that point at another table and had none, and on the open tasks. Nothing changes for the person: the queries that look rows up by
-- these columns (the tasks of a scope, the tasks of a person, the jobs of a project, the labels of a job, the notifications of a task ...) stop reading the whole
-- table once it has tens of thousands of rows. Small reference tables (types, categories, substrates, steps, shop layout) are left out: a scan of a few rows is as fast.
CREATE INDEX IF NOT EXISTS idx_tasks_scope ON tasks (scope_id) WHERE scope_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tasks_step ON tasks (step) WHERE step IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_tasks_open_dept ON tasks (department_id) WHERE status <> 'completed';
CREATE INDEX IF NOT EXISTS idx_task_assignments_employee ON task_assignments (employee_id);
CREATE INDEX IF NOT EXISTS idx_task_prerequisites_prerequisite ON task_prerequisites (prerequisite_id);
CREATE INDEX IF NOT EXISTS idx_task_materials_material ON task_materials (material_id);
CREATE INDEX IF NOT EXISTS idx_jobs_project ON jobs (project_id) WHERE project_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_projects_customer ON projects (customer_id);
CREATE INDEX IF NOT EXISTS idx_skids_job ON skids (job_id);
CREATE INDEX IF NOT EXISTS idx_notifications_task ON notifications (task_id) WHERE task_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_notifications_job ON notifications (job_id) WHERE job_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_notifications_material ON notifications (material_id) WHERE material_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_notification_reads_employee ON notification_reads (employee_id);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_log (actor_id) WHERE actor_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log (action, at DESC);
CREATE INDEX IF NOT EXISTS idx_item_steps_step ON item_steps (step);

-- A station (a shape of the shop plan) can belong to several departments, for example a bench that does fitting and welding: Setups > Assignment
-- lists it under each of them. The steps done at it stay the steps of one department each (a step has one department).
ALTER TABLE station_departments DROP CONSTRAINT IF EXISTS station_departments_pkey;
ALTER TABLE station_departments ADD PRIMARY KEY (station_id, department_id);

-- =====================================================================
-- Builds the whole CARE database from scratch, in order.
-- THIS DELETES ALL DATA in atp_care and rebuilds it.
-- From inside the sql folder:   mysql -u root -p < run_all.sql
-- =====================================================================
SOURCE 01_schema.sql;
SOURCE 02_sample_data.sql;
SOURCE 03_users.sql;
SOURCE 04_history.sql;
SOURCE 05_procedures.sql;
SOURCE 06_views.sql;
SOURCE 08_bulk_data.sql;      -- large generated data (5.6 MB)
SOURCE 09_demo_stories.sql;
-- 07_reports.sql only runs SELECTs; run it on its own when you need the results.

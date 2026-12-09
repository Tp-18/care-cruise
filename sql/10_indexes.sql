-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 10_indexes.sql : indexes that speed up two common queries (extra credit, Aditya)
-- Run AFTER 09_demo_stories.sql. build_db.sh / build_db.ps1 run it for you.
--
-- To see the before/after for the report, run tests/index_demo.sql instead:
-- it drops these indexes, shows EXPLAIN, creates them and shows EXPLAIN again.
-- =====================================================================

USE atp_care;

-- 1. Trips by sailing date.
--    Used by the home page ("next 6 departures", every visitor), the trips
--    page, the staff trips list and the dashboards.
CREATE INDEX APT_TRIP_START_IX ON APT_TRIP (START_DATETIME);

-- 2. Payments by date.
--    Used by the staff "All payments" page: its date filter and its
--    newest-first order. (InnoDB adds PAYMENT_ID to every secondary index,
--    so ORDER BY PAYMENT_DATE DESC, PAYMENT_ID DESC is covered too.)
CREATE INDEX APT_PAY_DATE_IX ON APT_PAYMENT (PAYMENT_DATE);

SHOW INDEX FROM APT_TRIP    WHERE Key_name = 'APT_TRIP_START_IX';
SHOW INDEX FROM APT_PAYMENT WHERE Key_name = 'APT_PAY_DATE_IX';

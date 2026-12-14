-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- tests/index_demo.sql : BEFORE and AFTER for the two indexes (for the report)
--
-- Open in MySQL Workbench and run the whole file (lightning bolt).
-- Workbench shows one result tab per EXPLAIN. Screenshot these 4 tabs:
--   Result 1 = index 1 BEFORE   Result 2 = index 2 BEFORE
--   Result 3 = index 1 AFTER    Result 4 = index 2 AFTER
-- Look at the columns  type / key / rows:
--   before: type = ALL, key = NULL, rows = the whole table,
--           Extra = "Using where; Using filesort" (reads and sorts every row)
--   after:  type = range, key = APT_TRIP_START_IX / APT_PAY_DATE_IX,
--           no filesort; index 2 also shows far fewer rows
-- Safe to run any number of times; it leaves both indexes in place.
-- =====================================================================

USE atp_care;
SET SESSION explain_format = 'TRADITIONAL';

-- ---- remove the indexes if they exist (so we can see "before") ----
SET @s = IF((SELECT COUNT(*) FROM information_schema.STATISTICS
             WHERE TABLE_SCHEMA = 'atp_care' AND TABLE_NAME = 'APT_TRIP'
               AND INDEX_NAME = 'APT_TRIP_START_IX') > 0,
            'ALTER TABLE APT_TRIP DROP INDEX APT_TRIP_START_IX', 'DO 0');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @s = IF((SELECT COUNT(*) FROM information_schema.STATISTICS
             WHERE TABLE_SCHEMA = 'atp_care' AND TABLE_NAME = 'APT_PAYMENT'
               AND INDEX_NAME = 'APT_PAY_DATE_IX') > 0,
            'ALTER TABLE APT_PAYMENT DROP INDEX APT_PAY_DATE_IX', 'DO 0');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- ---- BEFORE ----
-- Index 1 query: home page, next 6 sailings still open for booking
EXPLAIN
SELECT TRIP_ID, TRIP_NAME, START_DATETIME
  FROM APT_TRIP
 WHERE START_DATETIME > NOW() + INTERVAL 3 DAY
 ORDER BY START_DATETIME
 LIMIT 6;

-- Index 2 query: staff "All payments" page filtered to one month
EXPLAIN
SELECT PAYMENT_ID, PAYMENT_DATE, AMOUNT_USD, PAYMENT_METHOD, PAYMENT_STATUS, GROUP_ID
  FROM APT_PAYMENT
 WHERE PAYMENT_DATE BETWEEN '2026-10-01' AND '2026-10-31'
 ORDER BY PAYMENT_DATE DESC, PAYMENT_ID DESC;

-- ---- ADD THE INDEXES (same as 10_indexes.sql) ----
CREATE INDEX APT_TRIP_START_IX ON APT_TRIP (START_DATETIME);
CREATE INDEX APT_PAY_DATE_IX   ON APT_PAYMENT (PAYMENT_DATE);
-- ---- AFTER (exactly the same queries) ----
EXPLAIN
SELECT TRIP_ID, TRIP_NAME, START_DATETIME
  FROM APT_TRIP
 WHERE START_DATETIME > NOW() + INTERVAL 3 DAY
 ORDER BY START_DATETIME
 LIMIT 6;

EXPLAIN
SELECT PAYMENT_ID, PAYMENT_DATE, AMOUNT_USD, PAYMENT_METHOD, PAYMENT_STATUS, GROUP_ID
  FROM APT_PAYMENT
 WHERE PAYMENT_DATE BETWEEN '2026-10-01' AND '2026-10-31'
 ORDER BY PAYMENT_DATE DESC, PAYMENT_ID DESC;

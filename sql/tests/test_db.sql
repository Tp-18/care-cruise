-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- tests/test_db.sql : checks for the triggers, procedures and views
--
-- Run on a freshly built database (run_all.sql) with --force, because
-- several tests are SUPPOSED to fail with an error:
--     mysql -u root -p --force atp_care < tests/test_db.sql
-- Nothing here changes data permanently.
-- =====================================================================

USE atp_care;

-- ---------------------------------------------------------------------
-- TEST 1: price trigger logs who changed what (rolled back afterwards)
-- ---------------------------------------------------------------------
START TRANSACTION;
SET @app_user = 'test_dchen';
UPDATE APT_TRIP_STATEROOM SET PRICE_PER_NIGHT = 999.99 WHERE TRIP_ID = 3 AND STATEROOM_ID = 9;
UPDATE APT_TRIP_STATEROOM SET GROUP_ID = GROUP_ID      WHERE TRIP_ID = 3 AND STATEROOM_ID = 10;  -- not a price change
SELECT 'TEST 1 expect exactly 1 row, OLD 552.05 -> NEW 999.99 by test_dchen' AS TEST;
SELECT * FROM APT_TRIP_STATEROOM_HIST WHERE CHANGED_BY = 'test_dchen';
ROLLBACK;

-- ---------------------------------------------------------------------
-- TEST 2: payment trigger logs an UPDATE and a DELETE (rolled back)
-- ---------------------------------------------------------------------
START TRANSACTION;
SET @app_user = 'test_mgarcia';
UPDATE APT_PAYMENT SET AMOUNT_USD = 1000.00 WHERE PAYMENT_ID = 1;
DELETE FROM APT_PAYMENT WHERE PAYMENT_ID = 2;
SELECT 'TEST 2 expect 2 rows: UPDATE of payment 1, DELETE of payment 2' AS TEST;
SELECT HIST_ID, PAYMENT_ID, CHANGE_TYPE, OLD_AMOUNT, NEW_AMOUNT, CHANGED_BY
  FROM APT_PAYMENT_HIST WHERE CHANGED_BY = 'test_mgarcia';
ROLLBACK;
SET @app_user = NULL;

-- ---------------------------------------------------------------------
-- TEST 3: a room someone else booked cannot be booked
-- room 2 on trip 1 belongs to group 1; group 2 is also on trip 1
-- ---------------------------------------------------------------------
SELECT 'TEST 3 expect ERROR: Sorry, this room has just been booked by someone else.' AS TEST;
CALL APT_BOOK_ROOM(2, 2);

-- ---------------------------------------------------------------------
-- TEST 4: age rules
-- passenger 47 (Ananya Lee) is 2 on trip 17  -> no packages
-- passenger 3  (Lily Johnson) is 12 on trip 1 -> no bar
-- ---------------------------------------------------------------------
SELECT 'TEST 4a expect ERROR: Passengers under 6 cannot buy packages.' AS TEST;
CALL APT_BUY_PACKAGE(47, 3);
SELECT 'TEST 4b expect ERROR: Unlimited Bar is for ages 21+ (this passenger will be 12).' AS TEST;
CALL APT_BUY_PACKAGE(3, 2);

-- ---------------------------------------------------------------------
-- TEST 5: an Individual booking takes only one passenger (group 3)
-- ---------------------------------------------------------------------
SELECT 'TEST 5 expect ERROR: An Individual booking can have only one passenger.' AS TEST;
CALL APT_ADD_PASSENGER(3, 'Extra', 'Person', '1990-01-01', 'Male', 'American', NULL, NULL,
     '1 Main St', 'Miami', 'Florida', 'USA', '33101', @x);

-- ---------------------------------------------------------------------
-- TEST 6: cannot pay more than the balance
-- ---------------------------------------------------------------------
SELECT 'TEST 6 expect ERROR: Payment is more than the balance due ...' AS TEST;
CALL APT_MAKE_PAYMENT(1, 999999.00, 'PayPal', @x);

-- ---------------------------------------------------------------------
-- TEST 7: views return data
-- ---------------------------------------------------------------------
SELECT 'TEST 7 expect rows in all three views' AS TEST;
SELECT COUNT(*) AS BOOKINGS FROM APT_BOOKING_SUMMARY_V;
SELECT COUNT(*) AS TRIPS    FROM APT_TRIP_REVENUE_V;
SELECT COUNT(*) AS MONTHS   FROM APT_OWNER_KPI_V;

-- ---------------------------------------------------------------------
-- TEST 8 (manual, for the demo): two people booking the same room
-- Open TWO MySQL Workbench tabs (or two terminals) on atp_care.
--   Tab A:  START TRANSACTION;
--           SELECT * FROM APT_TRIP_STATEROOM
--            WHERE TRIP_ID = 3 AND STATEROOM_ID = 11 FOR UPDATE;   -- A holds the lock
--   Tab B:  CALL APT_BOOK_ROOM(5, 11);       -- group 5 is on trip 3: B WAITS
--   Tab A:  UPDATE APT_TRIP_STATEROOM SET GROUP_ID = 23
--            WHERE TRIP_ID = 3 AND STATEROOM_ID = 11;
--           COMMIT;                          -- A books it and releases the lock
--   Tab B:  now finishes with "Sorry, this room has just been booked by someone else."
-- Afterwards undo it:  UPDATE APT_TRIP_STATEROOM SET GROUP_ID = NULL
--                       WHERE TRIP_ID = 3 AND STATEROOM_ID = 11;
-- ---------------------------------------------------------------------

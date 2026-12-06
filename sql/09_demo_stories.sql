-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 09_demo_stories.sql : hand-made demo stories (Week 3, Aditya)
-- Run AFTER 08_bulk_data.sql (needs the procedures and views).
-- Everything goes through the stored procedures, exactly like the website,
-- so the history tables fill up the same way they will in the demo.
-- =====================================================================

USE atp_care;

SET @demo_hash = '$2b$12$RidqjVltSRTmkAA6FiumG.5xg4HWOwSSbjugz9WXT4ppiL3PKRgSe';  -- Care@2026

-- ---------------------------------------------------------------------
-- 1. Price changes by the pricing analyst (fills APT_TRIP_STATEROOM_HIST)
-- ---------------------------------------------------------------------
SET @app_user = 'dchen';
CALL APT_SET_ROOM_PRICE(1, 1, 489.00);    -- Haven Suite, trip 1: price up
CALL APT_SET_ROOM_PRICE(1, 1, 475.00);    -- ...then trimmed a little
CALL APT_SET_ROOM_PRICE(2, 6, 255.00);    -- trip 2: discount on an unsold room
CALL APT_SET_ROOM_PRICE(4, 13, 345.00);   -- trip 4: demand is up
CALL APT_SET_ROOM_PRICE(6, 22, 249.99);   -- trip 6: early-bird discount

-- ---------------------------------------------------------------------
-- 2. A new family signs up and books trip 4 (New York to the Islands)
--    Includes a 3-year-old (no packages allowed) and an 18-year-old (no bar).
-- ---------------------------------------------------------------------
SET @app_user = 'priya.shah';
CALL APT_REGISTER_CUSTOMER('Priya', 'Shah', 'priya.shah@gmail.com', '+1 212-555-0147',
                           'priya.shah', @demo_hash, @priya_user);
SELECT CUSTOMER_ID INTO @priya FROM APT_USER WHERE USER_ID = @priya_user;

CALL APT_CREATE_BOOKING(@priya, 4, 'Family', @g_shah);
CALL APT_ADD_PASSENGER(@g_shah, 'Priya', 'Shah', '1990-08-14', 'Female', 'American',
     'priya.shah@gmail.com', '+1 212-555-0147', '350 W 42nd St', 'New York', 'New York', 'USA', '10036', @p_priya);
CALL APT_ADD_PASSENGER(@g_shah, 'Rahul', 'Shah', '1988-02-03', 'Male', 'American',
     'rahul.shah@gmail.com', '+1 212-555-0148', '350 W 42nd St', 'New York', 'New York', 'USA', '10036', @p_rahul);
CALL APT_ADD_PASSENGER(@g_shah, 'Dev', 'Shah', '2008-06-01', 'Male', 'American',
     NULL, NULL, '350 W 42nd St', 'New York', 'New York', 'USA', '10036', @p_dev);
CALL APT_ADD_PASSENGER(@g_shah, 'Anika', 'Shah', '2023-05-10', 'Female', 'American',
     NULL, NULL, '350 W 42nd St', 'New York', 'New York', 'USA', '10036', @p_anika);

CALL APT_BOOK_ROOM(@g_shah, 13);
CALL APT_BOOK_ROOM(@g_shah, 14);

CALL APT_BUY_PACKAGE(@p_priya, 2);   -- Unlimited Bar (adult)
CALL APT_BUY_PACKAGE(@p_rahul, 2);   -- Unlimited Bar (adult)
CALL APT_BUY_PACKAGE(@p_rahul, 4);   -- Unlimited Internet
CALL APT_BUY_PACKAGE(@p_dev,   3);   -- Internet 200 Minutes (18, so no bar)
CALL APT_BUY_PACKAGE(@p_dev,   9);   -- Fitness Class Pass (16+)
CALL APT_BUY_PACKAGE(@p_priya, 6);   -- Spa Retreat (18+)

CALL APT_MAKE_PAYMENT(@g_shah, 1500.00, 'Credit Card', @pay1);
CALL APT_MAKE_PAYMENT(@g_shah, 1200.00, 'PayPal',      @pay2);

-- ---------------------------------------------------------------------
-- 3. Returning customer James Johnson books a solo trip (trip 6, Alaska)
--    then a payment is refunded by staff.
-- ---------------------------------------------------------------------
SET @app_user = 'james.johnson59';
CALL APT_CREATE_BOOKING(1, 6, 'Individual', @g_james);
CALL APT_ADD_PASSENGER(@g_james, 'James', 'Johnson', '1970-11-06', 'Male', 'American',
     'james.johnson59@outlook.com', '+1 916-678-6294', '245 W 34th St', 'New York', 'New York', 'USA', '10001', @p_james);
CALL APT_BOOK_ROOM(@g_james, 21);
CALL APT_BUY_PACKAGE(@p_james, 5);   -- Specialty Dining
CALL APT_MAKE_PAYMENT(@g_james, 800.00, 'Debit Card', @pay3);
CALL APT_MAKE_PAYMENT(@g_james, 300.00, 'Debit Card', @pay4);

SET @app_user = 'mgarcia';
CALL APT_REFUND_PAYMENT(@pay4);                  -- charged twice by mistake

-- staff correct the method and amount on an old Part 1 payment (fills APT_PAYMENT_HIST)
UPDATE APT_PAYMENT SET PAYMENT_METHOD = 'Credit Card' WHERE PAYMENT_ID = 5;
UPDATE APT_PAYMENT SET AMOUNT_USD = AMOUNT_USD - 50.00 WHERE PAYMENT_ID = 12;   -- typo fixed; group 7 now owes $50

-- ---------------------------------------------------------------------
-- 4. A friends' trip that gets cancelled (trip 8)
-- ---------------------------------------------------------------------
SET @app_user = 'wei.zhang';
CALL APT_REGISTER_CUSTOMER('Wei', 'Zhang', 'wei.zhang@yahoo.com', '+1 415-555-0190',
                           'wei.zhang', @demo_hash, @wei_user);
SELECT CUSTOMER_ID INTO @wei FROM APT_USER WHERE USER_ID = @wei_user;

CALL APT_CREATE_BOOKING(@wei, 8, 'Friends', @g_wei);
CALL APT_ADD_PASSENGER(@g_wei, 'Wei', 'Zhang', '1994-04-19', 'Male', 'Chinese',
     'wei.zhang@yahoo.com', '+1 415-555-0190', '88 King St', 'San Francisco', 'California', 'USA', '94107', @p_wei);
CALL APT_ADD_PASSENGER(@g_wei, 'Ben', 'Okafor', '1995-11-30', 'Male', 'Nigerian',
     'ben.okafor@gmail.com', NULL, '12 Folsom St', 'San Francisco', 'California', 'USA', '94105', @p_ben);
CALL APT_BOOK_ROOM(@g_wei, 30);
CALL APT_BUY_PACKAGE(@p_wei, 7);     -- Shore Excursion Bundle
CALL APT_MAKE_PAYMENT(@g_wei, 400.00, 'PayPal', @pay5);
CALL APT_CANCEL_BOOKING(@g_wei);     -- frees room 30, refunds the 400

-- ---------------------------------------------------------------------
-- 5. A customer who signed up but has not booked yet
-- ---------------------------------------------------------------------
SET @app_user = 'emma.wilson';
CALL APT_REGISTER_CUSTOMER('Emma', 'Wilson', 'emma.wilson@outlook.com', NULL,
                           'emma.wilson', @demo_hash, @emma_user);

SET @app_user = NULL;

-- Quick checks
SELECT 'price changes logged'   AS CHECK_NAME, COUNT(*) AS N_ROWS FROM APT_TRIP_STATEROOM_HIST
UNION ALL
SELECT 'payment changes logged',              COUNT(*)           FROM APT_PAYMENT_HIST
UNION ALL
SELECT 'logins',                              COUNT(*)           FROM APT_USER;

SELECT GROUP_ID, CUSTOMER_NAME, TRIP_NAME, BOOKING_STATUS, PASSENGERS, ROOM_NUMBERS,
       TOTAL_COST, TOTAL_PAID, TOTAL_REFUNDED, BALANCE_DUE
  FROM APT_BOOKING_SUMMARY_V
 WHERE CUSTOMER_NAME IN ('Priya Shah', 'James Johnson', 'Wei Zhang') AND GROUP_ID > 25;

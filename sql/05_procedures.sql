-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 05_procedures.sql : stored procedures for the website (Week 2, Aditya)
-- Run AFTER 04_history.sql.
--
-- Every procedure:
--   * runs as ONE transaction (all or nothing),
--   * rolls back and re-raises the error if anything fails,
--   * reports business-rule errors as SQLSTATE '45000' with a message
--     that can be shown to the user as it is (err.msg in mysql-connector).
--
--   APT_REGISTER_CUSTOMER  sign up: customer + login together
--   APT_CREATE_BOOKING     start a booking (passenger group) for a trip
--   APT_ADD_PASSENGER      add a traveller to a booking
--   APT_BOOK_ROOM          reserve a room; locks it so two people can't get it
--   APT_BUY_PACKAGE        buy a package; age rules (under 6 none, bar 21+)
--   APT_MAKE_PAYMENT       pay towards a booking
--   APT_REFUND_PAYMENT     mark a payment refunded (trigger logs it)
--   APT_SET_ROOM_PRICE     change a room price for a trip (trigger logs it)
--   APT_CANCEL_BOOKING     cancel: free rooms, drop packages, refund payments
-- =====================================================================

USE atp_care;

DROP PROCEDURE IF EXISTS APT_REGISTER_CUSTOMER;
DROP PROCEDURE IF EXISTS APT_CREATE_BOOKING;
DROP PROCEDURE IF EXISTS APT_ADD_PASSENGER;
DROP PROCEDURE IF EXISTS APT_BOOK_ROOM;
DROP PROCEDURE IF EXISTS APT_BUY_PACKAGE;
DROP PROCEDURE IF EXISTS APT_MAKE_PAYMENT;
DROP PROCEDURE IF EXISTS APT_REFUND_PAYMENT;
DROP PROCEDURE IF EXISTS APT_SET_ROOM_PRICE;
DROP PROCEDURE IF EXISTS APT_CANCEL_BOOKING;

DELIMITER $$

-- ---------------------------------------------------------------------
-- Sign up. Flask hashes the password with bcrypt and passes the hash.
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_REGISTER_CUSTOMER(
  IN  p_first_name    VARCHAR(30),
  IN  p_last_name     VARCHAR(30),
  IN  p_email         VARCHAR(60),
  IN  p_phone         VARCHAR(20),
  IN  p_username      VARCHAR(30),
  IN  p_password_hash VARCHAR(60),
  OUT p_user_id       INT)
BEGIN
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  IF EXISTS (SELECT 1 FROM APT_USER WHERE USERNAME = p_username) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'That username is already taken.';
  END IF;
  IF EXISTS (SELECT 1 FROM APT_CUSTOMER WHERE EMAIL = p_email) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'An account with that email already exists.';
  END IF;

  INSERT INTO APT_CUSTOMER (FIRST_NAME, LAST_NAME, EMAIL, PHONE)
  VALUES (p_first_name, p_last_name, p_email, NULLIF(p_phone, ''));

  INSERT INTO APT_USER (USERNAME, PASSWORD_HASH, USER_ROLE, CUSTOMER_ID)
  VALUES (p_username, p_password_hash, 'customer', LAST_INSERT_ID());

  SET p_user_id = LAST_INSERT_ID();
  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Start a booking: one passenger group on one trip.
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_CREATE_BOOKING(
  IN  p_customer_id INT,
  IN  p_trip_id     INT,
  IN  p_group_type  VARCHAR(15),
  OUT p_group_id    INT)
BEGIN
  DECLARE v_start DATETIME DEFAULT NULL;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  IF NOT EXISTS (SELECT 1 FROM APT_CUSTOMER WHERE CUSTOMER_ID = p_customer_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Customer not found.';
  END IF;

  SELECT START_DATETIME INTO v_start FROM APT_TRIP WHERE TRIP_ID = p_trip_id;
  IF v_start IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trip not found.';
  END IF;
    IF v_start <= NOW() + INTERVAL 3 DAY THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Bookings close 3 days before the trip sails.';
  END IF;

  INSERT INTO APT_PASSENGER_GROUP (GROUP_TYPE, TRIP_ID, CUSTOMER_ID)
  VALUES (p_group_type, p_trip_id, p_customer_id);

  SET p_group_id = LAST_INSERT_ID();
  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Add a traveller to a booking. An 'Individual' booking has one traveller.
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_ADD_PASSENGER(
  IN  p_group_id       INT,
  IN  p_first_name     VARCHAR(30),
  IN  p_last_name      VARCHAR(30),
  IN  p_birth_date     DATE,
  IN  p_gender         VARCHAR(10),
  IN  p_nationality    VARCHAR(30),
  IN  p_email          VARCHAR(60),
  IN  p_phone          VARCHAR(20),
  IN  p_street_address VARCHAR(100),
  IN  p_city           VARCHAR(40),
  IN  p_state_province VARCHAR(40),
  IN  p_country        VARCHAR(40),
  IN  p_postal_code    VARCHAR(10),
  OUT p_passenger_id   INT)
BEGIN
  DECLARE v_group_type VARCHAR(15) DEFAULT NULL;
  DECLARE v_status     VARCHAR(10) DEFAULT NULL;
  DECLARE v_start      DATETIME    DEFAULT NULL;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  -- lock the group row so two pages can't both add the "only" passenger
  SELECT g.GROUP_TYPE, g.BOOKING_STATUS, t.START_DATETIME
    INTO v_group_type, v_status, v_start
    FROM APT_PASSENGER_GROUP g
    JOIN APT_TRIP t ON t.TRIP_ID = g.TRIP_ID
   WHERE g.GROUP_ID = p_group_id
     FOR UPDATE;

  IF v_group_type IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found.';
  END IF;
  IF v_status = 'CANCELLED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This booking was cancelled.';
  END IF;
    IF v_start <= NOW() + INTERVAL 3 DAY THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Bookings close 3 days before the trip sails.';
  END IF;
  IF p_birth_date > CURDATE() THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Birth date cannot be in the future.';
  END IF;
  IF v_group_type = 'Individual'
     AND EXISTS (SELECT 1 FROM APT_PASSENGER WHERE GROUP_ID = p_group_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'An Individual booking can have only one passenger.';
  END IF;

  INSERT INTO APT_PASSENGER
    (FIRST_NAME, LAST_NAME, BIRTH_DATE, GENDER, NATIONALITY, EMAIL, PHONE,
     STREET_ADDRESS, CITY, STATE_PROVINCE, COUNTRY, POSTAL_CODE, GROUP_ID)
  VALUES
    (p_first_name, p_last_name, p_birth_date, p_gender, p_nationality,
     NULLIF(p_email, ''), NULLIF(p_phone, ''), p_street_address, p_city,
     NULLIF(p_state_province, ''), p_country, NULLIF(p_postal_code, ''), p_group_id);

  SET p_passenger_id = LAST_INSERT_ID();
  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Reserve one room for a booking.
-- SELECT ... FOR UPDATE locks that room's row: if two customers click
-- "Book" on the same room at the same moment, the second one waits until
-- the first commits, then sees the room is taken and gets an error.
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_BOOK_ROOM(
  IN p_group_id     INT,
  IN p_stateroom_id INT)
BEGIN
  DECLARE v_trip_id   INT         DEFAULT NULL;
  DECLARE v_status    VARCHAR(10) DEFAULT NULL;
  DECLARE v_start     DATETIME    DEFAULT NULL;
  DECLARE v_found     INT         DEFAULT 0;
  DECLARE v_booked_by INT         DEFAULT NULL;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT g.TRIP_ID, g.BOOKING_STATUS, t.START_DATETIME
    INTO v_trip_id, v_status, v_start
    FROM APT_PASSENGER_GROUP g
    JOIN APT_TRIP t ON t.TRIP_ID = g.TRIP_ID
   WHERE g.GROUP_ID = p_group_id;

  IF v_trip_id IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found.';
  END IF;
  IF v_status = 'CANCELLED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This booking was cancelled.';
  END IF;
  IF v_start <= NOW() + INTERVAL 3 DAY THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Bookings close 3 days before the trip sails.';
  END IF;

  -- the lock
  SELECT 1, GROUP_ID
    INTO v_found, v_booked_by
    FROM APT_TRIP_STATEROOM
   WHERE TRIP_ID = v_trip_id
     AND STATEROOM_ID = p_stateroom_id
     FOR UPDATE;

  IF v_found = 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'That room is not offered on this trip.';
  END IF;
  IF v_booked_by = p_group_id THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'You have already booked this room.';
  END IF;
  IF v_booked_by IS NOT NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Sorry, this room has just been booked by someone else.';
  END IF;

  UPDATE APT_TRIP_STATEROOM
     SET GROUP_ID = p_group_id
   WHERE TRIP_ID = v_trip_id
     AND STATEROOM_ID = p_stateroom_id;

  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Buy a package for one passenger.
-- Age is the passenger's age on the day the trip starts:
--   under 6           -> no packages at all
--   under MIN_AGE     -> not allowed (the bar package has MIN_AGE 21)
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_BUY_PACKAGE(
  IN p_passenger_id INT,
  IN p_package_id   INT)
BEGIN
  DECLARE v_birth    DATE        DEFAULT NULL;
  DECLARE v_start    DATETIME    DEFAULT NULL;
  DECLARE v_status   VARCHAR(10) DEFAULT NULL;
  DECLARE v_min_age  INT         DEFAULT NULL;
  DECLARE v_pkg_name VARCHAR(50) DEFAULT NULL;
  DECLARE v_age      INT;
  DECLARE v_msg      VARCHAR(200);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT p.BIRTH_DATE, t.START_DATETIME, g.BOOKING_STATUS
    INTO v_birth, v_start, v_status
    FROM APT_PASSENGER p
    JOIN APT_PASSENGER_GROUP g ON g.GROUP_ID = p.GROUP_ID
    JOIN APT_TRIP t            ON t.TRIP_ID  = g.TRIP_ID
   WHERE p.PASSENGER_ID = p_passenger_id;

  IF v_birth IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Passenger not found.';
  END IF;
  IF v_status = 'CANCELLED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This booking was cancelled.';
  END IF;
  IF v_start <= NOW() THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This trip has already sailed.';
  END IF;

  SELECT MIN_AGE, PACKAGE_NAME INTO v_min_age, v_pkg_name
    FROM APT_PACKAGE WHERE PACKAGE_ID = p_package_id;
  IF v_min_age IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Package not found.';
  END IF;

  SET v_age = TIMESTAMPDIFF(YEAR, v_birth, DATE(v_start));

  IF v_age < 6 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Passengers under 6 cannot buy packages.';
  END IF;
  IF v_age < v_min_age THEN
    -- kept under 128 characters (the MESSAGE_TEXT limit)
    SET v_msg = CONCAT(v_pkg_name, ' is for ages ', v_min_age,
                       '+ (this passenger will be ', v_age, ').');
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
  END IF;
  IF EXISTS (SELECT 1 FROM APT_PASSENGER_PACKAGE
              WHERE PASSENGER_ID = p_passenger_id AND PACKAGE_ID = p_package_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This passenger already has that package.';
  END IF;

  INSERT INTO APT_PASSENGER_PACKAGE (PURCHASE_DATE, PASSENGER_ID, PACKAGE_ID)
  VALUES (CURDATE(), p_passenger_id, p_package_id);

  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Pay towards a booking. Cannot pay more than what is still owed.
-- (Uses APT_BOOKING_SUMMARY_V from 06_views.sql.)
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_MAKE_PAYMENT(
  IN  p_group_id   INT,
  IN  p_amount     DECIMAL(10,2),
  IN  p_method     VARCHAR(20),
  OUT p_payment_id INT)
BEGIN
  DECLARE v_status  VARCHAR(10)   DEFAULT NULL;
  DECLARE v_rooms   INT           DEFAULT 0;
    DECLARE v_balance DECIMAL(12,2) DEFAULT 0;
  DECLARE v_beds    INT           DEFAULT 0;
  DECLARE v_need    INT           DEFAULT 0;
  DECLARE v_msg     VARCHAR(200);
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  -- lock the group so two payments at once can't both pass the balance check
  SELECT BOOKING_STATUS INTO v_status
    FROM APT_PASSENGER_GROUP WHERE GROUP_ID = p_group_id
     FOR UPDATE;

  IF v_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found.';
  END IF;
  IF v_status = 'CANCELLED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This booking was cancelled.';
  END IF;
  IF p_amount IS NULL OR p_amount <= 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment amount must be more than 0.';
  END IF;

  SELECT ROOMS_BOOKED, BALANCE_DUE INTO v_rooms, v_balance
    FROM APT_BOOKING_SUMMARY_V WHERE GROUP_ID = p_group_id;

    -- Everyone aged 5+ on the sailing day needs a bed (Part 1, Assumption 11)
  SELECT COALESCE(SUM(ty.NUM_BEDS), 0) INTO v_beds
    FROM APT_TRIP_STATEROOM ts
    JOIN APT_STATEROOM st      ON ts.STATEROOM_ID = st.STATEROOM_ID
    JOIN APT_STATEROOM_TYPE ty ON st.TYPE_ID = ty.TYPE_ID
   WHERE ts.GROUP_ID = p_group_id;

  SELECT COUNT(*) INTO v_need
    FROM APT_PASSENGER p
    JOIN APT_PASSENGER_GROUP g ON p.GROUP_ID = g.GROUP_ID
    JOIN APT_TRIP t            ON g.TRIP_ID = t.TRIP_ID
   WHERE p.GROUP_ID = p_group_id
     AND TIMESTAMPDIFF(YEAR, p.BIRTH_DATE, t.START_DATETIME) >= 5;

  IF v_need > v_beds THEN
    SET v_msg = CONCAT(v_need, ' passenger(s) need a bed but your rooms have ', v_beds,
                       '. Please book another room before paying.');
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
  END IF;
  IF p_amount > v_balance THEN
    SET v_msg = CONCAT('Payment is more than the balance due ($', FORMAT(GREATEST(v_balance, 0), 2), ').');
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
  END IF;

  INSERT INTO APT_PAYMENT (PAYMENT_DATE, AMOUNT_USD, PAYMENT_METHOD, GROUP_ID)
  VALUES (CURDATE(), p_amount, p_method, p_group_id);

  SET p_payment_id = LAST_INSERT_ID();
  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Refund a payment (employee). The row stays; status becomes REFUNDED.
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_REFUND_PAYMENT(
  IN p_payment_id INT)
BEGIN
  DECLARE v_status VARCHAR(10) DEFAULT NULL;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT PAYMENT_STATUS INTO v_status
    FROM APT_PAYMENT WHERE PAYMENT_ID = p_payment_id
     FOR UPDATE;

  IF v_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment not found.';
  END IF;
  IF v_status = 'REFUNDED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This payment was already refunded.';
  END IF;

  UPDATE APT_PAYMENT SET PAYMENT_STATUS = 'REFUNDED' WHERE PAYMENT_ID = p_payment_id;

  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Change the per-night price of a room on a trip (employee).
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_SET_ROOM_PRICE(
  IN p_trip_id      INT,
  IN p_stateroom_id INT,
  IN p_new_price    DECIMAL(8,2))
BEGIN
  DECLARE v_found INT DEFAULT 0;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT 1 INTO v_found
    FROM APT_TRIP_STATEROOM
   WHERE TRIP_ID = p_trip_id AND STATEROOM_ID = p_stateroom_id
     FOR UPDATE;

  IF v_found = 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'That room is not offered on this trip.';
  END IF;
  IF p_new_price IS NULL OR p_new_price <= 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Price must be more than 0.';
  END IF;

  UPDATE APT_TRIP_STATEROOM
     SET PRICE_PER_NIGHT = p_new_price
   WHERE TRIP_ID = p_trip_id AND STATEROOM_ID = p_stateroom_id;

  COMMIT;
END$$

-- ---------------------------------------------------------------------
-- Cancel a booking before the trip starts.
-- Frees the rooms, removes packages, refunds every paid payment.
-- Passengers stay on record; the group is marked CANCELLED.
-- ---------------------------------------------------------------------
CREATE PROCEDURE APT_CANCEL_BOOKING(
  IN p_group_id INT)
BEGIN
  DECLARE v_status VARCHAR(10) DEFAULT NULL;
  DECLARE v_start  DATETIME    DEFAULT NULL;
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT g.BOOKING_STATUS, t.START_DATETIME INTO v_status, v_start
    FROM APT_PASSENGER_GROUP g
    JOIN APT_TRIP t ON t.TRIP_ID = g.TRIP_ID
   WHERE g.GROUP_ID = p_group_id
     FOR UPDATE;

  IF v_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Booking not found.';
  END IF;
  IF v_status = 'CANCELLED' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'This booking is already cancelled.';
  END IF;
  IF v_start <= NOW() THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'A trip that has already sailed cannot be cancelled.';
  END IF;

  UPDATE APT_TRIP_STATEROOM SET GROUP_ID = NULL WHERE GROUP_ID = p_group_id;

  DELETE pp FROM APT_PASSENGER_PACKAGE pp
    JOIN APT_PASSENGER p ON p.PASSENGER_ID = pp.PASSENGER_ID
   WHERE p.GROUP_ID = p_group_id;

  UPDATE APT_PAYMENT SET PAYMENT_STATUS = 'REFUNDED'
   WHERE GROUP_ID = p_group_id AND PAYMENT_STATUS = 'PAID';

  UPDATE APT_PASSENGER_GROUP SET BOOKING_STATUS = 'CANCELLED' WHERE GROUP_ID = p_group_id;

  COMMIT;
END$$

DELIMITER ;

SHOW PROCEDURE STATUS WHERE Db = 'atp_care';

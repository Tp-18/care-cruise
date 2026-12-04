-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 03_users.sql : logins and roles (Week 1, Aditya)
-- Run AFTER 01_schema.sql and 02_sample_data.sql.
--
--   1. Part 2 changes to Part 1 tables (auto-numbered ids, payment status)
--   2. APT_CUSTOMER  - people who sign up on the website
--   3. APT_EMPLOYEE  - staff and the owner
--   4. APT_USER      - one login per customer or employee
--   5. Demo logins   - every demo password is  Care@2026
--
-- Why APT_CUSTOMER and not "user linked to a passenger":
--   An APT_PASSENGER row needs a birth date, an address and a GROUP_ID,
--   and a group needs a trip. A person who has just signed up has none of
--   those yet. So the login belongs to a customer, and each booking
--   (APT_PASSENGER_GROUP) records which customer made it.
-- =====================================================================

USE atp_care;

-- ---------------------------------------------------------------------
-- 1. CHANGES TO PART 1 TABLES
-- ---------------------------------------------------------------------

-- Let MySQL number new rows, so the website never has to guess the next id.
-- (FOREIGN_KEY_CHECKS must be off to change a column that other tables reference.)
SET FOREIGN_KEY_CHECKS = 0;
ALTER TABLE APT_PASSENGER_GROUP MODIFY GROUP_ID      INT NOT NULL AUTO_INCREMENT COMMENT 'Group number';
ALTER TABLE APT_PASSENGER       MODIFY PASSENGER_ID  INT NOT NULL AUTO_INCREMENT COMMENT 'Unique passenger identifier';
ALTER TABLE APT_PAYMENT         MODIFY PAYMENT_ID    INT NOT NULL AUTO_INCREMENT COMMENT 'Unique payment transaction identifier';
ALTER TABLE APT_TRIP            MODIFY TRIP_ID       INT NOT NULL AUTO_INCREMENT COMMENT 'Unique trip number';
ALTER TABLE APT_PORT            MODIFY PORT_ID       INT NOT NULL AUTO_INCREMENT COMMENT 'Unique port identifier';
ALTER TABLE APT_SHIP            MODIFY SHIP_ID       INT NOT NULL AUTO_INCREMENT COMMENT 'Unique ship identifier';
ALTER TABLE APT_STATEROOM       MODIFY STATEROOM_ID  INT NOT NULL AUTO_INCREMENT COMMENT 'Unique stateroom identifier';
ALTER TABLE APT_STATEROOM_TYPE  MODIFY TYPE_ID       INT NOT NULL AUTO_INCREMENT COMMENT 'Unique stateroom type identifier';
ALTER TABLE APT_PACKAGE         MODIFY PACKAGE_ID    INT NOT NULL AUTO_INCREMENT COMMENT 'Unique package identifier';
ALTER TABLE APT_RESTAURANT      MODIFY RESTAURANT_ID INT NOT NULL AUTO_INCREMENT COMMENT 'Unique restaurant identifier';
ALTER TABLE APT_ACTIVITY        MODIFY ACTIVITY_ID   INT NOT NULL AUTO_INCREMENT COMMENT 'Unique activity identifier';
SET FOREIGN_KEY_CHECKS = 1;

-- Refunds: a payment is never deleted, it is marked REFUNDED (and the
-- trigger in 04_history.sql logs the change).
ALTER TABLE APT_PAYMENT
  ADD COLUMN PAYMENT_STATUS VARCHAR(10) NOT NULL DEFAULT 'PAID' COMMENT 'PAID or REFUNDED',
  ADD CONSTRAINT APT_PAY_STATUS_CK CHECK (PAYMENT_STATUS IN ('PAID', 'REFUNDED'));

-- ---------------------------------------------------------------------
-- 2-4. NEW TABLES
-- ---------------------------------------------------------------------

SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS APT_USER, APT_EMPLOYEE, APT_CUSTOMER;
SET FOREIGN_KEY_CHECKS = 1;

CREATE TABLE APT_CUSTOMER (
  CUSTOMER_ID INT         NOT NULL AUTO_INCREMENT COMMENT 'Unique customer identifier',
  FIRST_NAME  VARCHAR(30) NOT NULL COMMENT 'Customer first name',
  LAST_NAME   VARCHAR(30) NOT NULL COMMENT 'Customer last name',
  EMAIL       VARCHAR(60) NOT NULL COMMENT 'Customer email, one account per email',
  PHONE       VARCHAR(20)     NULL COMMENT 'Customer contact phone',
  CREATED_AT  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'When the customer signed up',
  CONSTRAINT APT_CUSTOMER_PK PRIMARY KEY (CUSTOMER_ID),
  CONSTRAINT APT_CUST_EMAIL_UK UNIQUE (EMAIL),
  CONSTRAINT APT_CUST_EMAIL_CK CHECK (EMAIL LIKE '%_@_%._%')
) COMMENT = 'People who registered on the website; they make bookings';

CREATE TABLE APT_EMPLOYEE (
  EMPLOYEE_ID INT         NOT NULL AUTO_INCREMENT COMMENT 'Unique employee identifier',
  FIRST_NAME  VARCHAR(30) NOT NULL COMMENT 'Employee first name',
  LAST_NAME   VARCHAR(30) NOT NULL COMMENT 'Employee last name',
  EMAIL       VARCHAR(60) NOT NULL COMMENT 'Work email',
  PHONE       VARCHAR(20)     NULL COMMENT 'Work phone',
  JOB_TITLE   VARCHAR(40) NOT NULL COMMENT 'Job title, e.g. Reservations Agent or Owner',
  HIRE_DATE   DATE        NOT NULL COMMENT 'Date the employee was hired',
  CONSTRAINT APT_EMPLOYEE_PK PRIMARY KEY (EMPLOYEE_ID),
  CONSTRAINT APT_EMP_EMAIL_UK UNIQUE (EMAIL)
) COMMENT = 'CARE staff, including the owner';

CREATE TABLE APT_USER (
  USER_ID       INT         NOT NULL AUTO_INCREMENT COMMENT 'Unique login identifier',
  USERNAME      VARCHAR(30) NOT NULL COMMENT 'Login name',
  PASSWORD_HASH VARCHAR(60) NOT NULL COMMENT 'bcrypt hash of the password, never the password itself',
  USER_ROLE     VARCHAR(10) NOT NULL COMMENT 'customer, employee or owner',
  CUSTOMER_ID   INT             NULL COMMENT 'FK to APT_CUSTOMER; set when USER_ROLE is customer',
  EMPLOYEE_ID   INT             NULL COMMENT 'FK to APT_EMPLOYEE; set when USER_ROLE is employee or owner',
  IS_ACTIVE     TINYINT(1)  NOT NULL DEFAULT 1 COMMENT '1 = can log in, 0 = disabled',
  CREATED_AT    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'When the login was created',
  LAST_LOGIN    DATETIME        NULL COMMENT 'Last successful login',
  CONSTRAINT APT_USER_PK PRIMARY KEY (USER_ID),
  CONSTRAINT APT_USER_NAME_UK UNIQUE (USERNAME),
  CONSTRAINT APT_USER_CUST_UK UNIQUE (CUSTOMER_ID),
  CONSTRAINT APT_USER_EMP_UK  UNIQUE (EMPLOYEE_ID),
  CONSTRAINT APT_USER_ROLE_CK CHECK (USER_ROLE IN ('customer', 'employee', 'owner')),
  -- a customer login points to a customer; a staff/owner login points to an employee
  CONSTRAINT APT_USER_LINK_CK CHECK (
        (USER_ROLE = 'customer' AND CUSTOMER_ID IS NOT NULL AND EMPLOYEE_ID IS NULL)
     OR (USER_ROLE IN ('employee', 'owner') AND EMPLOYEE_ID IS NOT NULL AND CUSTOMER_ID IS NULL)),
  CONSTRAINT APT_USER_CUSTOMER_FK FOREIGN KEY (CUSTOMER_ID) REFERENCES APT_CUSTOMER (CUSTOMER_ID),
  CONSTRAINT APT_USER_EMPLOYEE_FK FOREIGN KEY (EMPLOYEE_ID) REFERENCES APT_EMPLOYEE (EMPLOYEE_ID)
) COMMENT = 'Website logins; role decides which pages a user can open';

-- Each booking remembers the customer who made it ("My bookings"),
-- and whether it was cancelled.
ALTER TABLE APT_PASSENGER_GROUP
  ADD COLUMN CUSTOMER_ID    INT         NULL COMMENT 'FK to APT_CUSTOMER; customer who made the booking',
  ADD COLUMN BOOKING_STATUS VARCHAR(10) NOT NULL DEFAULT 'ACTIVE' COMMENT 'ACTIVE or CANCELLED',
  ADD CONSTRAINT APT_GROUP_CUSTOMER_FK FOREIGN KEY (CUSTOMER_ID) REFERENCES APT_CUSTOMER (CUSTOMER_ID),
  ADD CONSTRAINT APT_GROUP_STATUS_CK CHECK (BOOKING_STATUS IN ('ACTIVE', 'CANCELLED'));

-- ---------------------------------------------------------------------
-- 5. DEMO LOGINS  (password for all: Care@2026, bcrypt cost 12)
-- ---------------------------------------------------------------------

SET @demo_hash = '$2b$12$RidqjVltSRTmkAA6FiumG.5xg4HWOwSSbjugz9WXT4ppiL3PKRgSe';

-- Staff and owner
INSERT INTO APT_EMPLOYEE (EMPLOYEE_ID, FIRST_NAME, LAST_NAME, EMAIL, PHONE, JOB_TITLE, HIRE_DATE) VALUES
  (1, 'Olivia', 'Carter', 'olivia.carter@carecruise.com', '+1 305-555-0101', 'Owner',               '2015-03-01'),
  (2, 'Alex',   'Morgan', 'alex.morgan@carecruise.com',   '+1 305-555-0102', 'System Administrator', '2019-06-15'),
  (3, 'Maria',  'Garcia', 'maria.garcia@carecruise.com',  '+1 305-555-0103', 'Reservations Manager', '2020-01-10'),
  (4, 'David',  'Chen',   'david.chen@carecruise.com',    '+1 305-555-0104', 'Pricing Analyst',      '2021-09-01'),
  (5, 'Sara',   'Patel',  'sara.patel@carecruise.com',    '+1 305-555-0105', 'Guest Services Agent', '2023-04-17');

INSERT INTO APT_USER (USERNAME, PASSWORD_HASH, USER_ROLE, EMPLOYEE_ID) VALUES
  ('owner',   @demo_hash, 'owner',    1),
  ('admin',   @demo_hash, 'employee', 2),
  ('mgarcia', @demo_hash, 'employee', 3),
  ('dchen',   @demo_hash, 'employee', 4),
  ('spatel',  @demo_hash, 'employee', 5);

-- Customers: the first adult with an email in each Part 1 group becomes the
-- customer who booked it (customer id = group id). Login = part of the email
-- before the @, e.g. james.johnson59
INSERT INTO APT_CUSTOMER (CUSTOMER_ID, FIRST_NAME, LAST_NAME, EMAIL, PHONE)
SELECT p.GROUP_ID, p.FIRST_NAME, p.LAST_NAME, p.EMAIL, p.PHONE
  FROM APT_PASSENGER p
 WHERE p.PASSENGER_ID = (SELECT MIN(p2.PASSENGER_ID)
                           FROM APT_PASSENGER p2
                          WHERE p2.GROUP_ID = p.GROUP_ID
                            AND p2.EMAIL IS NOT NULL);

UPDATE APT_PASSENGER_GROUP g
   SET g.CUSTOMER_ID = g.GROUP_ID
 WHERE g.GROUP_ID IN (SELECT c.CUSTOMER_ID FROM APT_CUSTOMER c);

INSERT INTO APT_USER (USERNAME, PASSWORD_HASH, USER_ROLE, CUSTOMER_ID)
SELECT SUBSTRING_INDEX(c.EMAIL, '@', 1), @demo_hash, 'customer', c.CUSTOMER_ID
  FROM APT_CUSTOMER c;

COMMIT;

-- Quick check: 5 staff logins + 25 customer logins
SELECT USER_ROLE, COUNT(*) AS LOGINS FROM APT_USER GROUP BY USER_ROLE;

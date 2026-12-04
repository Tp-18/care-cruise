-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 04_history.sql : price and payment history, kept by triggers (Week 1, Aditya)
-- Run AFTER 03_users.sql.
--
-- Who made a change: the website runs   SET @app_user = '<username>'
-- on its connection before an UPDATE/DELETE. If it is not set (for example
-- a change typed into MySQL Workbench), the MySQL account name is stored.
--
-- No foreign keys on purpose: history must survive even if the trip,
-- room or payment it describes is deleted later.
-- =====================================================================

USE atp_care;

DROP TRIGGER IF EXISTS APT_TS_PRICE_AU_TRG;
DROP TRIGGER IF EXISTS APT_PAYMENT_AU_TRG;
DROP TRIGGER IF EXISTS APT_PAYMENT_AD_TRG;
DROP TABLE IF EXISTS APT_TRIP_STATEROOM_HIST, APT_PAYMENT_HIST;

CREATE TABLE APT_TRIP_STATEROOM_HIST (
  HIST_ID      INT          NOT NULL AUTO_INCREMENT COMMENT 'Unique history row',
  TRIP_ID      INT          NOT NULL COMMENT 'Trip whose room price changed',
  STATEROOM_ID INT          NOT NULL COMMENT 'Stateroom whose price changed',
  OLD_PRICE    DECIMAL(8,2) NOT NULL COMMENT 'Price per night before the change',
  NEW_PRICE    DECIMAL(8,2) NOT NULL COMMENT 'Price per night after the change',
  CHANGED_BY   VARCHAR(60)  NOT NULL COMMENT 'Website username (or MySQL account) that made the change',
  CHANGED_AT   DATETIME     NOT NULL COMMENT 'When the change was made',
  CONSTRAINT APT_TS_HIST_PK PRIMARY KEY (HIST_ID),
  INDEX APT_TS_HIST_ROOM_IX (TRIP_ID, STATEROOM_ID)
) COMMENT = 'Every change to APT_TRIP_STATEROOM.PRICE_PER_NIGHT';

CREATE TABLE APT_PAYMENT_HIST (
  HIST_ID      INT           NOT NULL AUTO_INCREMENT COMMENT 'Unique history row',
  PAYMENT_ID   INT           NOT NULL COMMENT 'Payment that was changed or deleted',
  GROUP_ID     INT           NOT NULL COMMENT 'Group the payment belongs to',
  CHANGE_TYPE  VARCHAR(10)   NOT NULL COMMENT 'UPDATE or DELETE',
  OLD_AMOUNT   DECIMAL(10,2) NOT NULL COMMENT 'Amount before the change',
  NEW_AMOUNT   DECIMAL(10,2)     NULL COMMENT 'Amount after the change; null for DELETE',
  OLD_METHOD   VARCHAR(20)   NOT NULL COMMENT 'Payment method before the change',
  NEW_METHOD   VARCHAR(20)       NULL COMMENT 'Payment method after the change; null for DELETE',
  OLD_STATUS   VARCHAR(10)   NOT NULL COMMENT 'PAID or REFUNDED before the change',
  NEW_STATUS   VARCHAR(10)       NULL COMMENT 'PAID or REFUNDED after the change; null for DELETE',
  OLD_PAY_DATE DATE          NOT NULL COMMENT 'Payment date before the change',
  NEW_PAY_DATE DATE              NULL COMMENT 'Payment date after the change; null for DELETE',
  CHANGED_BY   VARCHAR(60)   NOT NULL COMMENT 'Website username (or MySQL account) that made the change',
  CHANGED_AT   DATETIME      NOT NULL COMMENT 'When the change was made',
  CONSTRAINT APT_PAY_HIST_PK PRIMARY KEY (HIST_ID),
  CONSTRAINT APT_PAY_HIST_TYPE_CK CHECK (CHANGE_TYPE IN ('UPDATE', 'DELETE')),
  INDEX APT_PAY_HIST_PAY_IX (PAYMENT_ID)
) COMMENT = 'Every update or delete of an APT_PAYMENT row';

DELIMITER $$

-- Log a room price change (booking a room changes GROUP_ID only, so it is not logged)
CREATE TRIGGER APT_TS_PRICE_AU_TRG
AFTER UPDATE ON APT_TRIP_STATEROOM
FOR EACH ROW
BEGIN
  IF NOT (OLD.PRICE_PER_NIGHT <=> NEW.PRICE_PER_NIGHT) THEN
    INSERT INTO APT_TRIP_STATEROOM_HIST
      (TRIP_ID, STATEROOM_ID, OLD_PRICE, NEW_PRICE, CHANGED_BY, CHANGED_AT)
    VALUES
      (NEW.TRIP_ID, NEW.STATEROOM_ID, OLD.PRICE_PER_NIGHT, NEW.PRICE_PER_NIGHT,
       COALESCE(@app_user, CURRENT_USER()), NOW());
  END IF;
END$$

-- Log any real change to a payment (edit or refund)
CREATE TRIGGER APT_PAYMENT_AU_TRG
AFTER UPDATE ON APT_PAYMENT
FOR EACH ROW
BEGIN
  IF NOT (OLD.AMOUNT_USD     <=> NEW.AMOUNT_USD
      AND OLD.PAYMENT_METHOD <=> NEW.PAYMENT_METHOD
      AND OLD.PAYMENT_STATUS <=> NEW.PAYMENT_STATUS
      AND OLD.PAYMENT_DATE   <=> NEW.PAYMENT_DATE
      AND OLD.GROUP_ID       <=> NEW.GROUP_ID) THEN
    INSERT INTO APT_PAYMENT_HIST
      (PAYMENT_ID, GROUP_ID, CHANGE_TYPE,
       OLD_AMOUNT, NEW_AMOUNT, OLD_METHOD, NEW_METHOD,
       OLD_STATUS, NEW_STATUS, OLD_PAY_DATE, NEW_PAY_DATE,
       CHANGED_BY, CHANGED_AT)
    VALUES
      (OLD.PAYMENT_ID, OLD.GROUP_ID, 'UPDATE',
       OLD.AMOUNT_USD, NEW.AMOUNT_USD, OLD.PAYMENT_METHOD, NEW.PAYMENT_METHOD,
       OLD.PAYMENT_STATUS, NEW.PAYMENT_STATUS, OLD.PAYMENT_DATE, NEW.PAYMENT_DATE,
       COALESCE(@app_user, CURRENT_USER()), NOW());
  END IF;
END$$

-- Log a deleted payment
CREATE TRIGGER APT_PAYMENT_AD_TRG
AFTER DELETE ON APT_PAYMENT
FOR EACH ROW
BEGIN
  INSERT INTO APT_PAYMENT_HIST
    (PAYMENT_ID, GROUP_ID, CHANGE_TYPE,
     OLD_AMOUNT, OLD_METHOD, OLD_STATUS, OLD_PAY_DATE,
     CHANGED_BY, CHANGED_AT)
  VALUES
    (OLD.PAYMENT_ID, OLD.GROUP_ID, 'DELETE',
     OLD.AMOUNT_USD, OLD.PAYMENT_METHOD, OLD.PAYMENT_STATUS, OLD.PAYMENT_DATE,
     COALESCE(@app_user, CURRENT_USER()), NOW());
END$$

DELIMITER ;

SHOW TRIGGERS;

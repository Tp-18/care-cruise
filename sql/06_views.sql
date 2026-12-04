-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 06_views.sql : views for the pages and dashboards (Week 2, Aditya)
-- Run AFTER 05_procedures.sql.
--
--   APT_BOOKING_SUMMARY_V  one row per booking   -> My bookings, All bookings, payment page
--   APT_TRIP_REVENUE_V     one row per trip      -> employee reports / dashboard
--   APT_OWNER_KPI_V        one row per month     -> owner dashboard
--
-- Money rules:
--   nights        = days between the trip's start date and end date
--   room cost     = price per night x nights, for every room the group booked
--   package cost  = PER_NIGHT price x nights, or the PER_TRIP price once
--   paid          = payments with status PAID (refunds are not counted)
--   Revenue is counted in the month the trip STARTS.
-- =====================================================================

USE atp_care;

-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW APT_BOOKING_SUMMARY_V AS
SELECT g.GROUP_ID,
       g.GROUP_TYPE,
       g.BOOKING_STATUS,
       g.CUSTOMER_ID,
       CONCAT(c.FIRST_NAME, ' ', c.LAST_NAME)                    AS CUSTOMER_NAME,
       t.TRIP_ID,
       t.TRIP_NAME,
       t.START_DATETIME,
       t.END_DATETIME,
       DATEDIFF(t.END_DATETIME, t.START_DATETIME)                AS NIGHTS,
       s.SHIP_NAME,
       sp.PORT_NAME                                              AS START_PORT,
       ep.PORT_NAME                                              AS END_PORT,
       COALESCE(px.PASSENGERS, 0)                                AS PASSENGERS,
       COALESCE(rm.ROOMS_BOOKED, 0)                              AS ROOMS_BOOKED,
       rm.ROOM_NUMBERS,
       COALESCE(rm.NIGHTLY_RATE, 0)
         * DATEDIFF(t.END_DATETIME, t.START_DATETIME)            AS ROOM_TOTAL,
       COALESCE(pk.PACKAGE_TOTAL, 0)                             AS PACKAGE_TOTAL,
       COALESCE(rm.NIGHTLY_RATE, 0)
         * DATEDIFF(t.END_DATETIME, t.START_DATETIME)
         + COALESCE(pk.PACKAGE_TOTAL, 0)                         AS TOTAL_COST,
       COALESCE(pay.TOTAL_PAID, 0)                               AS TOTAL_PAID,
       COALESCE(pay.TOTAL_REFUNDED, 0)                           AS TOTAL_REFUNDED,
       COALESCE(rm.NIGHTLY_RATE, 0)
         * DATEDIFF(t.END_DATETIME, t.START_DATETIME)
         + COALESCE(pk.PACKAGE_TOTAL, 0)
         - COALESCE(pay.TOTAL_PAID, 0)                           AS BALANCE_DUE
  FROM APT_PASSENGER_GROUP g
  JOIN APT_TRIP  t  ON t.TRIP_ID  = g.TRIP_ID
  JOIN APT_SHIP  s  ON s.SHIP_ID  = t.SHIP_ID
  JOIN APT_PORT  sp ON sp.PORT_ID = t.START_PORT_ID
  JOIN APT_PORT  ep ON ep.PORT_ID = t.END_PORT_ID
  LEFT JOIN APT_CUSTOMER c ON c.CUSTOMER_ID = g.CUSTOMER_ID
  LEFT JOIN (SELECT GROUP_ID, COUNT(*) AS PASSENGERS
               FROM APT_PASSENGER
              GROUP BY GROUP_ID) px  ON px.GROUP_ID = g.GROUP_ID
  LEFT JOIN (SELECT ts.GROUP_ID,
                    COUNT(*)                AS ROOMS_BOOKED,
                    SUM(ts.PRICE_PER_NIGHT) AS NIGHTLY_RATE,
                    GROUP_CONCAT(st.ROOM_NO ORDER BY st.ROOM_NO SEPARATOR ', ') AS ROOM_NUMBERS
               FROM APT_TRIP_STATEROOM ts
               JOIN APT_STATEROOM st ON st.STATEROOM_ID = ts.STATEROOM_ID
              WHERE ts.GROUP_ID IS NOT NULL
              GROUP BY ts.GROUP_ID) rm ON rm.GROUP_ID = g.GROUP_ID
  LEFT JOIN (SELECT p.GROUP_ID,
                    SUM(CASE WHEN k.PRICE_BASIS = 'PER_NIGHT'
                             THEN k.PRICE * DATEDIFF(t2.END_DATETIME, t2.START_DATETIME)
                             ELSE k.PRICE END) AS PACKAGE_TOTAL
               FROM APT_PASSENGER_PACKAGE pp
               JOIN APT_PASSENGER       p  ON p.PASSENGER_ID = pp.PASSENGER_ID
               JOIN APT_PACKAGE         k  ON k.PACKAGE_ID   = pp.PACKAGE_ID
               JOIN APT_PASSENGER_GROUP g2 ON g2.GROUP_ID    = p.GROUP_ID
               JOIN APT_TRIP            t2 ON t2.TRIP_ID     = g2.TRIP_ID
              GROUP BY p.GROUP_ID) pk ON pk.GROUP_ID = g.GROUP_ID
  LEFT JOIN (SELECT GROUP_ID,
                    SUM(CASE WHEN PAYMENT_STATUS = 'PAID'     THEN AMOUNT_USD ELSE 0 END) AS TOTAL_PAID,
                    SUM(CASE WHEN PAYMENT_STATUS = 'REFUNDED' THEN AMOUNT_USD ELSE 0 END) AS TOTAL_REFUNDED
               FROM APT_PAYMENT
              GROUP BY GROUP_ID) pay ON pay.GROUP_ID = g.GROUP_ID;

-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW APT_TRIP_REVENUE_V AS
SELECT t.TRIP_ID,
       t.TRIP_NAME,
       s.SHIP_NAME,
       t.START_DATETIME,
       t.END_DATETIME,
       COALESCE(b.BOOKINGS, 0)                                   AS TOTAL_BOOKINGS,
       COALESCE(b.PASSENGERS, 0)                                 AS TOTAL_PASSENGERS,
       COALESCE(r.ROOMS_OFFERED, 0)                              AS ROOMS_OFFERED,
       COALESCE(r.ROOMS_BOOKED, 0)                               AS ROOMS_BOOKED,
       ROUND(100 * COALESCE(r.ROOMS_BOOKED, 0) / NULLIF(r.ROOMS_OFFERED, 0), 1) AS OCCUPANCY_PCT,
       COALESCE(b.ROOM_REVENUE, 0)                               AS ROOM_REVENUE,
       COALESCE(b.PACKAGE_REVENUE, 0)                            AS PACKAGE_REVENUE,
       COALESCE(b.ROOM_REVENUE, 0) + COALESCE(b.PACKAGE_REVENUE, 0) AS TOTAL_REVENUE,
       COALESCE(b.PAYMENTS_RECEIVED, 0)                          AS PAYMENTS_RECEIVED
  FROM APT_TRIP t
  JOIN APT_SHIP s ON s.SHIP_ID = t.SHIP_ID
  LEFT JOIN (SELECT TRIP_ID,
                    COUNT(*)           AS BOOKINGS,
                    SUM(PASSENGERS)    AS PASSENGERS,
                    SUM(ROOM_TOTAL)    AS ROOM_REVENUE,
                    SUM(PACKAGE_TOTAL) AS PACKAGE_REVENUE,
                    SUM(TOTAL_PAID)    AS PAYMENTS_RECEIVED
               FROM APT_BOOKING_SUMMARY_V
              WHERE BOOKING_STATUS = 'ACTIVE'
              GROUP BY TRIP_ID) b ON b.TRIP_ID = t.TRIP_ID
  LEFT JOIN (SELECT TRIP_ID,
                    COUNT(*)        AS ROOMS_OFFERED,
                    COUNT(GROUP_ID) AS ROOMS_BOOKED
               FROM APT_TRIP_STATEROOM
              GROUP BY TRIP_ID) r ON r.TRIP_ID = t.TRIP_ID;

-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW APT_OWNER_KPI_V AS
SELECT DATE_FORMAT(START_DATETIME, '%Y-%m')                      AS REPORT_MONTH,
       COUNT(*)                                                  AS TRIPS,
       SUM(TOTAL_PASSENGERS)                                     AS PASSENGERS,
       SUM(ROOM_REVENUE)                                         AS ROOM_REVENUE,
       SUM(PACKAGE_REVENUE)                                      AS PACKAGE_REVENUE,
       SUM(TOTAL_REVENUE)                                        AS TOTAL_REVENUE,
       SUM(PAYMENTS_RECEIVED)                                    AS PAYMENTS_RECEIVED,
       ROUND(100 * SUM(ROOMS_BOOKED) / NULLIF(SUM(ROOMS_OFFERED), 0), 1) AS OCCUPANCY_PCT
  FROM APT_TRIP_REVENUE_V
 GROUP BY DATE_FORMAT(START_DATETIME, '%Y-%m');

-- Quick look
SELECT * FROM APT_OWNER_KPI_V ORDER BY REPORT_MONTH;

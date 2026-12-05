-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 07_reports.sql : the 6 required report queries (Week 3, Aditya)
-- Run AFTER 06_views.sql (and ideally 08_demo_data.sql, for more rows).
-- Each query answers a business question; put the question, the SQL and a
-- screenshot of the result in the report.
-- =====================================================================

USE atp_care;

-- ---------------------------------------------------------------------
-- Q1. Table joins with at least 3 tables
-- Passenger manifest for one sailing: every passenger on an active booking,
-- their age on the trip and the customer who booked them.
-- Tables: APT_PASSENGER, APT_PASSENGER_GROUP, APT_TRIP, APT_SHIP, APT_CUSTOMER
-- ---------------------------------------------------------------------
SELECT t.TRIP_ID,
       COALESCE(t.TRIP_NAME, CONCAT('Trip ', t.TRIP_ID))       AS TRIP,
       s.SHIP_NAME,
       DATE(t.START_DATETIME)                                  AS SAILS_ON,
       g.GROUP_ID,
       g.GROUP_TYPE,
       CONCAT(p.FIRST_NAME, ' ', p.LAST_NAME)                  AS PASSENGER,
       TIMESTAMPDIFF(YEAR, p.BIRTH_DATE, DATE(t.START_DATETIME)) AS AGE_ON_TRIP,
       CONCAT(c.FIRST_NAME, ' ', c.LAST_NAME)                  AS BOOKED_BY
  FROM APT_PASSENGER p
  JOIN APT_PASSENGER_GROUP g ON g.GROUP_ID    = p.GROUP_ID
  JOIN APT_TRIP            t ON t.TRIP_ID     = g.TRIP_ID
  JOIN APT_SHIP            s ON s.SHIP_ID     = t.SHIP_ID
  LEFT JOIN APT_CUSTOMER   c ON c.CUSTOMER_ID = g.CUSTOMER_ID
 WHERE g.BOOKING_STATUS = 'ACTIVE'
   AND t.TRIP_ID = 263            -- Bahamas Breeze, sailing Dec 12-19 (demo week)
 ORDER BY g.GROUP_ID, p.PASSENGER_ID;

-- ---------------------------------------------------------------------
-- Q2. Multi-row subquery
-- Bookings that sail in the next 60 days and still have NO payment.
-- (who reservations should call before bookings close 3 days out)
-- The subquery returns many GROUP_IDs; NOT IN keeps the groups missing from it.
-- ---------------------------------------------------------------------
SELECT g.GROUP_ID,
       CONCAT(c.FIRST_NAME, ' ', c.LAST_NAME)                  AS CUSTOMER,
       c.EMAIL,
       COALESCE(t.TRIP_NAME, CONCAT('Trip ', t.TRIP_ID))       AS TRIP,
       DATE(t.START_DATETIME)                                  AS SAILS_ON,
       DATEDIFF(t.START_DATETIME, NOW())                       AS DAYS_LEFT
  FROM APT_PASSENGER_GROUP g
  JOIN APT_TRIP t          ON t.TRIP_ID     = g.TRIP_ID
  LEFT JOIN APT_CUSTOMER c ON c.CUSTOMER_ID = g.CUSTOMER_ID
 WHERE g.BOOKING_STATUS = 'ACTIVE'
   AND t.START_DATETIME BETWEEN NOW() AND NOW() + INTERVAL 60 DAY
   AND g.GROUP_ID NOT IN (SELECT p.GROUP_ID
                            FROM APT_PAYMENT p
                           WHERE p.PAYMENT_STATUS = 'PAID')
 ORDER BY t.START_DATETIME, g.GROUP_ID;

-- ---------------------------------------------------------------------
-- Q3. Correlated subquery
-- Rooms priced above the average room price on THEIR OWN trip.
-- The inner query runs once per outer row, using that row's TRIP_ID.
-- ---------------------------------------------------------------------
SELECT ts.TRIP_ID,
       st.ROOM_NO,
       ty.TYPE_NAME,
       ts.PRICE_PER_NIGHT,
       (SELECT ROUND(AVG(x.PRICE_PER_NIGHT), 2)
          FROM APT_TRIP_STATEROOM x
         WHERE x.TRIP_ID = ts.TRIP_ID)                         AS TRIP_AVG_PRICE,
       CASE WHEN ts.GROUP_ID IS NULL THEN 'Available' ELSE 'Booked' END AS ROOM_STATUS
  FROM APT_TRIP_STATEROOM ts
  JOIN APT_STATEROOM      st ON st.STATEROOM_ID = ts.STATEROOM_ID
  JOIN APT_STATEROOM_TYPE ty ON ty.TYPE_ID      = st.TYPE_ID
 WHERE ts.PRICE_PER_NIGHT > (SELECT AVG(x.PRICE_PER_NIGHT)
                               FROM APT_TRIP_STATEROOM x
                              WHERE x.TRIP_ID = ts.TRIP_ID)
 ORDER BY ts.TRIP_ID, ts.PRICE_PER_NIGHT DESC;

-- ---------------------------------------------------------------------
-- Q4. SET operator (UNION)
-- Every port CARE uses, and how it is used: as a departure port, an
-- arrival port, or a stop along the way.
-- ---------------------------------------------------------------------
SELECT p.PORT_NAME, p.CITY, p.COUNTRY, 'Departure port' AS PORT_ROLE
  FROM APT_PORT p
 WHERE p.PORT_ID IN (SELECT START_PORT_ID FROM APT_TRIP)
UNION
SELECT p.PORT_NAME, p.CITY, p.COUNTRY, 'Arrival port'
  FROM APT_PORT p
 WHERE p.PORT_ID IN (SELECT END_PORT_ID FROM APT_TRIP)
UNION
SELECT p.PORT_NAME, p.CITY, p.COUNTRY, 'Stop on itinerary'
  FROM APT_PORT p
 WHERE p.PORT_ID IN (SELECT PORT_ID FROM APT_PORT_STOP)
 ORDER BY PORT_NAME, PORT_ROLE;

-- ---------------------------------------------------------------------
-- Q5. WITH clause (common table expression)
-- Revenue per ship compared with the fleet average.
-- ---------------------------------------------------------------------
WITH SHIP_REVENUE AS (
  SELECT SHIP_NAME,
         COUNT(*)           AS TRIPS,
         SUM(TOTAL_REVENUE) AS REVENUE
    FROM APT_TRIP_REVENUE_V
   GROUP BY SHIP_NAME
),
FLEET AS (
  SELECT AVG(REVENUE) AS AVG_REVENUE FROM SHIP_REVENUE
)
SELECT sr.SHIP_NAME,
       sr.TRIPS,
       sr.REVENUE,
       ROUND(f.AVG_REVENUE, 2)                                 AS FLEET_AVG,
       ROUND(sr.REVENUE - f.AVG_REVENUE, 2)                    AS DIFF_FROM_AVG,
       CASE WHEN sr.REVENUE >= f.AVG_REVENUE THEN 'Above average' ELSE 'Below average' END AS PERFORMANCE
  FROM SHIP_REVENUE sr
 CROSS JOIN FLEET f
 ORDER BY sr.REVENUE DESC;

-- ---------------------------------------------------------------------
-- Q6. TOP-N
-- Top 5 most popular packages, by number sold and revenue.
-- ---------------------------------------------------------------------
SELECT k.PACKAGE_NAME,
       k.PRICE_BASIS,
       COUNT(*)                                                AS TIMES_SOLD,
       SUM(CASE WHEN k.PRICE_BASIS = 'PER_NIGHT'
                THEN k.PRICE * DATEDIFF(t.END_DATETIME, t.START_DATETIME)
                ELSE k.PRICE END)                              AS REVENUE
  FROM APT_PASSENGER_PACKAGE pp
  JOIN APT_PACKAGE         k ON k.PACKAGE_ID   = pp.PACKAGE_ID
  JOIN APT_PASSENGER       p ON p.PASSENGER_ID = pp.PASSENGER_ID
  JOIN APT_PASSENGER_GROUP g ON g.GROUP_ID     = p.GROUP_ID
  JOIN APT_TRIP            t ON t.TRIP_ID      = g.TRIP_ID
 GROUP BY k.PACKAGE_ID, k.PACKAGE_NAME, k.PRICE_BASIS
 ORDER BY TIMES_SOLD DESC, REVENUE DESC
 LIMIT 5;

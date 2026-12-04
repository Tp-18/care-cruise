# Demo guide: which record to show for each example

After `run_all.sql`, the database holds **332 trips (Jan 2026 to Dec 2028), 16 ships, 743 staterooms, about 4,200 customers, 17,000+ passengers, 27,000 package sales and 8,200 payments**. The generator checks every business rule before it writes a single row.

The password for every login is `Care@2026`. Dates in the data are "as of" Dec 4, 2026. The website compares against `NOW()`, so on Dec 15 a few trips will have moved from upcoming to sailing.

## Trips

| Show | Use |
|---|---|
| A trip sailing during the demo (Dec 12–19) | trip **263**, Bahamas Breeze, CARE Tradewind |
| Sold out: the holiday cruise, 70/70 rooms | trip **320**, Holiday Caribbean Celebration, Dec 20 |
| Sold out in the past | trips **216** and **104** |
| Empty future trip, 0 bookings | trip **246**, Riviera Romance, Jul 2027 |
| Longest (14 nights) / shortest (3 nights) | trip **25** / trip **33** |
| One-way trip (different start and end port) | trip **238**, Barcelona ↔ Civitavecchia |
| Mediterranean, Alaska, Mexico, Bermuda, Caribbean | all five regions exist; filter `APT_TRIP_REVENUE_V` by month |
| Finished trips, fully paid | any trip that starts before Dec 2026 |
| Far future, mostly empty | trips in 2028 |

## Customers and bookings (log in as these)

| Show | Login | Booking (group) |
|---|---|---|
| Loyal customer with 6 trips | `keisha.jackson311` | groups 391, 1168, 1701, 3132, 4033, 4164 |
| Family reunion: 10 people, 3+ rooms | `saanvi.iyer417` | group **92** (trip 312) |
| Big unpaid balance ($13,013.50, $0 paid) | `kevin.thompson331` | group **3475** |
| Cancelled booking, payments refunded | `saoirse.ryan617` | group **2858** |
| Signed up, never booked (empty "My bookings") | `ethan.fraser364`, `maria.taylor936`, `lan.li931` | none |
| Hand-made stories (09 file) | `priya.shah`, `james.johnson59` | the Shah family on trip 4, James's solo trip 6 |

## Age rules (try these live on the "Buy packages" page)

| Show | Passenger | Expected result |
|---|---|---|
| Under 6: no packages | passenger **9109** (age 3, group 2793) | any package is refused |
| 18–20: no bar | passenger **9170** (18) or **9172** (20), group 2807 | Unlimited Bar refused; Spa (18+) allowed |
| Oldest guest | passenger **3122**, Aurora Bianchi, 91 | |
| Youngest guest | passenger **16505**, age 0 | |

## Staff (log in as these)

| Role | Logins |
|---|---|
| Owner (read-only dashboards) | `owner` |
| Pricing (in price history) | `dchen`, `ohaddad`, `lbennett` |
| Finance (refunds and corrections in payment history) | `npetrova`, `bcarter`, `mgarcia` |
| Others | `admin`, `prao`, `tfischer`, `gkim`, `abello`, `mlin`, … (20 staff in total) |

## Payment history has every kind of change
- Refunds of duplicate charges
- Refunds from cancelled bookings
- Payment-method corrections
- Amount typos fixed (e.g. 10× the real amount)
- 6 deleted test payments, where the row is gone but the history stays

## Spread, in one query each

```sql
-- passengers by age band
SELECT CASE WHEN a < 6 THEN '0-5' WHEN a < 18 THEN '6-17' WHEN a < 21 THEN '18-20'
            WHEN a < 65 THEN '21-64' ELSE '65+' END AS AGE_BAND, COUNT(*) AS PASSENGERS
  FROM (SELECT TIMESTAMPDIFF(YEAR, p.BIRTH_DATE, DATE(t.START_DATETIME)) AS a
          FROM APT_PASSENGER p JOIN APT_PASSENGER_GROUP g ON g.GROUP_ID = p.GROUP_ID
          JOIN APT_TRIP t ON t.TRIP_ID = g.TRIP_ID) x
 GROUP BY AGE_BAND;

-- passengers by nationality (17 nationalities)
SELECT NATIONALITY, COUNT(*) FROM APT_PASSENGER GROUP BY NATIONALITY ORDER BY 2 DESC;

-- bookings by payment state
SELECT CASE WHEN BOOKING_STATUS = 'CANCELLED' THEN 'Cancelled'
            WHEN TOTAL_PAID = 0 THEN 'Unpaid'
            WHEN BALANCE_DUE > 0 THEN 'Part paid' ELSE 'Paid in full' END AS STATE, COUNT(*)
  FROM APT_BOOKING_SUMMARY_V GROUP BY STATE;

-- occupancy spread
SELECT CASE WHEN OCCUPANCY_PCT = 100 THEN 'Sold out' WHEN OCCUPANCY_PCT >= 70 THEN '70-99%'
            WHEN OCCUPANCY_PCT >= 30 THEN '30-69%' WHEN OCCUPANCY_PCT > 0 THEN '1-29%' ELSE 'Empty' END AS BAND, COUNT(*)
  FROM APT_TRIP_REVENUE_V GROUP BY BAND;
```

## Changing the data
Edit `tools/generate_bulk_data.py` and run `python tools/generate_bulk_data.py`. The same seed gives the same data every time. If any rule breaks, the script stops and writes nothing.

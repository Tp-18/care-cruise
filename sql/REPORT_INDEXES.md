# Report section: indexes (extra credit)

Screenshots come from `sql/tests/index_demo.sql` in MySQL Workbench (result tabs 1–4). The indexes themselves are in `sql/10_indexes.sql`, which the build scripts run.

## Index 1: `APT_TRIP_START_IX` on `APT_TRIP(START_DATETIME)`
**Query:** the home page's "next 6 departures" (`WHERE START_DATETIME > NOW() + INTERVAL 3 DAY ORDER BY START_DATETIME LIMIT 6`). Every visitor runs it, and the trips page, staff trips list and dashboards filter on the same column.

**Before:** `type = ALL`, `key = NULL`, Extra = "Using where; Using filesort". MySQL read all 332 trips, sorted them by date, then kept 6.
**After:** `type = range`, `key = APT_TRIP_START_IX`, no filesort. The index is already in date order, so MySQL jumps to the first open sailing, reads the next 6 entries and stops.

(EXPLAIN's `rows` column may still say about 226, because it estimates the matching range and ignores `LIMIT`; the real saving is the missing filesort and the early stop.)

**Why it's faster:** the work no longer grows with the number of trips; it stays at about 6 index lookups whether there are 300 or 300,000 trips.

## Index 2: `APT_PAY_DATE_IX` on `APT_PAYMENT(PAYMENT_DATE)`
**Query:** the staff "All payments" page filtered to a date range (October 2026), newest first.

**Before:** `type = ALL`, `key = NULL`, about 8,300 rows read, plus a filesort.
**After:** `type = range`, `key = APT_PAY_DATE_IX`. Only about 865 October payments are read, already in date order.

**Why it's faster:** the index works like the index at the back of a book. MySQL looks up where October starts and reads only that slice, about 10% of the table here, and the share gets smaller as more payments pile up.

## Limitation (worth stating in the report)
The Browse trips page lists all open sailings with no `LIMIT`. That's 226 of 332 trips (68%), so MySQL still reads the whole table there: when most rows match, a full scan is cheaper than 226 separate index lookups. The index helps queries that return a small slice (the home page, date-range searches), not queries that return most of the table.

# Report section: 6 SQL queries

The full SQL is in `sql/07_reports.sql`. For each query, paste it into the report, then a screenshot of the result from MySQL Workbench (after `bash sql/build_db.sh`), then its business purpose line.

| # | Required type | Question it answers | Business purpose (one line for the report) |
|---|---|---|---|
| Q1 | Join of 3+ tables (5 tables) | Who is on the Bahamas Breeze sailing (trip 263), how old they are on the trip, and who booked them | The boarding manifest that the ship and port staff need for check-in and the onboard age rules |
| Q2 | Multi-row subquery (`NOT IN`) | Which bookings sail in the next 60 days with no payment at all | A call list for reservations, so they can chase payment before bookings close 3 days before sailing |
| Q3 | Correlated subquery | Which rooms are priced above the average for their own trip | Shows the pricing analyst the premium rooms on each sailing, as a check on whether the price tiers make sense |
| Q4 | Set operator (`UNION`) | Every port CARE uses, labelled as departure, arrival or stop | One list of the ports for port contracts, parking and airport transfer planning |
| Q5 | `WITH` clause (2 CTEs) | Revenue per ship compared with the fleet average | Lets the owner see which ships earn above or below average when planning routes and refits |
| Q6 | TOP-N (`ORDER BY … LIMIT 5`) | The 5 best-selling packages, by number sold and revenue | Tells marketing which onboard packages to promote and bundle |

## Notes for the screenshots
- **Q1 and Q2 change with the date:** they use trip 263 and `NOW()`, so take the screenshots close to the demo. Q2 returns about 70–80 bookings in the week of Dec 9–15.
- **Q3 returns thousands of rows:** the screenshot only needs the first screen, with the row count visible at the bottom of Workbench.
- **Q5 and Q6 depend on the views and the bulk data,** so build the database with `build_db.sh` first.

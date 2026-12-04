# CARE database: how to use it from Flask

This covers the database side of Project Part II (Aditya). Each section below says which file it comes from.

## Build the database

From inside the `sql` folder:

```
mysql -u root -p < run_all.sql
```

This **wipes and rebuilds** `atp_care` (files 01–06, then 08 and 09). `08_bulk_data.sql` is about 5.6 MB of generated data and may take a little while to load. Re-run it whenever someone pushes a change to any SQL file, so all three databases stay the same. In MySQL Workbench, open and run 01 → 06, then 08, then 09, in that order (for the big 08 file use File → Run SQL Script instead of opening it in the editor).

Test it: `mysql -u root -p --force atp_care < tests/test_db.sql` (several tests are meant to show an error).

## Demo logins (password for all: `Care@2026`)

See `DEMO_GUIDE.md` for which trip, booking or passenger to show for each demo example.

| Role | Usernames |
|---|---|
| owner | `owner` |
| employee | `admin`, `mgarcia`, `dchen`, `spatel` |
| customer | `james.johnson59`, `liam.kim47`, `priya.shah`, `emma.wilson`, … (one per Part 1 group: the part of the email before the @) |

## Change from the plan: logins belong to a customer, not a passenger

A passenger needs a birth date, an address and a group, and a group needs a trip. Someone who has just registered has none of those. So:

- `APT_CUSTOMER` holds exactly what the Register form asks for: first name, last name, email, phone.
- `APT_USER.CUSTOMER_ID` is set for customers. `APT_USER.EMPLOYEE_ID` is set for staff and the owner.
- `APT_PASSENGER_GROUP.CUSTOMER_ID` records who made each booking. "My bookings" filters on it.

## Login (Tirth)

```python
cur.execute("""
    SELECT USER_ID, USERNAME, PASSWORD_HASH, USER_ROLE, CUSTOMER_ID, EMPLOYEE_ID
      FROM APT_USER
     WHERE USERNAME = %s AND IS_ACTIVE = 1
""", (username,))
u = cur.fetchone()
if u and bcrypt.checkpw(password.encode(), u["PASSWORD_HASH"].encode()):
    session["user_id"]     = u["USER_ID"]
    session["username"]    = u["USERNAME"]
    session["role"]        = u["USER_ROLE"]        # 'customer' | 'employee' | 'owner'
    session["customer_id"] = u["CUSTOMER_ID"]
    cur.execute("UPDATE APT_USER SET LAST_LOGIN = NOW() WHERE USER_ID = %s", (u["USER_ID"],))
    conn.commit()
```

## Register

```python
pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
out = cur.callproc("APT_REGISTER_CUSTOMER",
                   (first, last, email, phone, username, pw_hash, 0))
new_user_id = out[-1]
conn.commit()
```

## Calling procedures and showing errors

Every procedure runs as its own transaction. A broken rule raises an error whose message is ready to show the user:

```python
import mysql.connector
try:
    cur.execute("SET @app_user = %s", (session["username"],))   # for the history triggers
    cur.callproc("APT_BOOK_ROOM", (group_id, stateroom_id))
    conn.commit()
    flash("Room booked!", "success")
except mysql.connector.Error as err:
    conn.rollback()
    if err.errno == 1213:              # deadlock: retry once, then show an error
        ...
    flash(err.msg if err.sqlstate == "45000" else "Something went wrong.", "error")
```

**Always run `SET @app_user = <username>` before any change**, so the price and payment history show who made it.

| Procedure | Arguments | Returns (last value of `callproc`) |
|---|---|---|
| `APT_REGISTER_CUSTOMER` | first, last, email, phone, username, password_hash, 0 | new USER_ID |
| `APT_CREATE_BOOKING` | customer_id, trip_id, group_type (`Family`/`Friends`/`Individual`), 0 | new GROUP_ID |
| `APT_ADD_PASSENGER` | group_id, first, last, birth_date, gender, nationality, email, phone, street, city, state, country, postal, 0 | new PASSENGER_ID |
| `APT_BOOK_ROOM` | group_id, stateroom_id | — |
| `APT_BUY_PACKAGE` | passenger_id, package_id | — |
| `APT_MAKE_PAYMENT` | group_id, amount, method, 0 | new PAYMENT_ID |
| `APT_REFUND_PAYMENT` | payment_id | — |
| `APT_SET_ROOM_PRICE` | trip_id, stateroom_id, new_price | — |
| `APT_CANCEL_BOOKING` | group_id | — |

The procedures check the business rules, but **not** who is asking. Flask still has to make sure a customer only touches their own bookings, for example `WHERE GROUP_ID = %s AND CUSTOMER_ID = %s` on `APT_BOOKING_SUMMARY_V` before calling anything.

Rules enforced inside the procedures:
- **Rooms:** a room can't be booked twice. The row is locked with `SELECT … FOR UPDATE`.
- **Package ages:** no packages under 6, and nothing under the package's `MIN_AGE`, so the bar is 21+. Age is counted on the day the trip starts.
- **Group size:** an `Individual` booking has one passenger.
- **Payments:** you can't pay more than the balance due, and you can't pay before booking a room.
- **Changes after sailing:** nothing can be changed once the trip has sailed, and cancelled bookings are locked.

## Views (for pages)

| View | One row per | Use on |
|---|---|---|
| `APT_BOOKING_SUMMARY_V` | booking (group) | My bookings, All bookings, payment page (`BALANCE_DUE`) |
| `APT_TRIP_REVENUE_V` | trip | employee dashboard (revenue, `OCCUPANCY_PCT`) |
| `APT_OWNER_KPI_V` | month (`REPORT_MONTH`) | owner dashboard charts |

## History pages

- Price history: `SELECT * FROM APT_TRIP_STATEROOM_HIST ORDER BY CHANGED_AT DESC`
- Payment history: `SELECT * FROM APT_PAYMENT_HIST ORDER BY CHANGED_AT DESC`

Both are filled by triggers. The website never writes to them.

## Changes made to Part 1 tables

- `APT_PASSENGER.PHONE` is now VARCHAR(20). 21 sample phone numbers were too long for 15, and that made the passenger insert fail.
- The main id columns are now `AUTO_INCREMENT`, so new rows get their id automatically.
- `APT_PAYMENT.PAYMENT_STATUS` is new: `PAID` or `REFUNDED`.
- `APT_PASSENGER_GROUP.CUSTOMER_ID` and `BOOKING_STATUS` are new: `ACTIVE` or `CANCELLED`.

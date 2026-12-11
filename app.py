from functools import wraps
import os
import bcrypt
from flask import Flask, render_template, abort, request, session, redirect, url_for, flash
from db import get_db
import re
import random
import mysql.connector
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from flask_wtf.csrf import CSRFProtect, CSRFError

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")
csrf = CSRFProtect(app)

USERNAME_RE = re.compile(r"[A-Za-z0-9._]{3,30}")


def suggest_usernames(cur, first, last, taken):
    """Make a few free usernames from the person's name."""
    f = re.sub(r"[^a-z0-9]", "", first.lower())
    l = re.sub(r"[^a-z0-9]", "", last.lower())
    ideas = []
    if f and l:
        ideas += [f"{f}.{l}", f"{f}_{l}", f"{f[0]}{l}", f"{f}{l[0]}"]
    ideas += [f"{taken}{random.randint(10, 99)}" for _ in range(3)]
    if f and l:
        ideas += [f"{f}.{l}{random.randint(10, 99)}" for _ in range(2)]

    # keep only valid, unique ones that aren't the taken name
    ideas = [u for u in dict.fromkeys(ideas) if USERNAME_RE.fullmatch(u) and u != taken]
    if not ideas:
        return []

    # ask the database which of these already exist, in one query
    marks = ", ".join(["%s"] * len(ideas))
    cur.execute(f"SELECT USERNAME FROM APT_USER WHERE USERNAME IN ({marks})", ideas)
    used = {row["USERNAME"] for row in cur.fetchall()}
    return [u for u in ideas if u not in used][:3]


def role_required(*roles):
    """Only let logged-in users with one of these roles open the page."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in first.", "error")
                return redirect(url_for("login"))
            if session.get("role") not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator

def booking_status(b, beds_needed, beds_have):
    """Return (status, what's missing) for a booking."""
    if b["PASSENGERS"] == 0:
        return "Incomplete", "Add passengers"
    if b["ROOMS_BOOKED"] == 0:
        return "Incomplete", "Book a room"
    if beds_needed > beds_have:
        return "Incomplete", f"Needs {beds_needed - beds_have} more bed(s)"
    if b["TOTAL_PAID"] <= 0:
        return "Incomplete", "Payment due"
    return "Confirmed", ""

def run_proc(name, args):
    """Call one of Aditya's stored procedures.
    Returns (results, None) if it worked, or (None, error message) if not."""
    for attempt in range(2):
        conn = get_db()
        cur = conn.cursor()
        try:
            # tell the history triggers who is making this change
            cur.execute("SET @app_user = %s", (session.get("username"),))
            result = cur.callproc(name, args)
            conn.commit()
            return result, None
        except mysql.connector.Error as err:
            conn.rollback()
            if err.errno == 1213 and attempt == 0:
                continue  # deadlock: try once more
            if err.errno == 1205:
                return None, "Someone else is updating this booking right now. Please try again in a moment."
            if err.sqlstate == "45000":
                return None, err.msg  # a friendly message from Aditya's procedure
            return None, "Something went wrong. Please try again."
        finally:
            cur.close()
            conn.close()

@app.errorhandler(mysql.connector.Error)
def database_busy(err):
    """Module 5: if any page hits a lock timeout (1205) or deadlock (1213),
    show a friendly message instead of a crash page."""
    if getattr(err, "errno", None) in (1205, 1213):
        flash("Someone else is updating this right now. Please try again in a moment.", "error")
        return redirect(request.referrer or url_for("home"))
    raise err         
   
@app.errorhandler(CSRFError)
def csrf_failed(err):
    """CSRF: the form had no valid token (old page, expired session, or a forged request)."""
    flash("Your form expired or wasn't valid. Please try again.", "error")
    return redirect(request.referrer or url_for("home"))

@app.route("/")
def home():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    # Next 6 departures, with their port stops and cheapest free room
    cur.execute("""
        SELECT t.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, t.END_DATETIME,
               s.SHIP_NAME, sp.CITY AS START_CITY, ep.CITY AS END_CITY,
               (SELECT GROUP_CONCAT(p.CITY ORDER BY ps.STOP_SEQ SEPARATOR ', ')
                  FROM APT_PORT_STOP ps JOIN APT_PORT p ON ps.PORT_ID = p.PORT_ID
                 WHERE ps.TRIP_ID = t.TRIP_ID) AS STOPS,
               (SELECT MIN(ts.PRICE_PER_NIGHT) FROM APT_TRIP_STATEROOM ts
                 WHERE ts.TRIP_ID = t.TRIP_ID AND ts.GROUP_ID IS NULL) AS FROM_PRICE
        FROM APT_TRIP t
        JOIN APT_SHIP s  ON t.SHIP_ID = s.SHIP_ID
        JOIN APT_PORT sp ON t.START_PORT_ID = sp.PORT_ID
        JOIN APT_PORT ep ON t.END_PORT_ID = ep.PORT_ID
        WHERE t.START_DATETIME > NOW() + INTERVAL 3 DAY
        ORDER BY t.START_DATETIME
        LIMIT 6
    """)
    upcoming = cur.fetchall()

    # Numbers for the hero stat boxes
    cur.execute("""
        SELECT (SELECT COUNT(*) FROM APT_TRIP WHERE START_DATETIME > NOW()) AS TRIPS,
               (SELECT COUNT(*) FROM APT_SHIP)                  AS SHIPS,
               (SELECT COUNT(*) FROM APT_PORT)                  AS PORTS,
               (SELECT COUNT(DISTINCT COUNTRY) FROM APT_PORT)   AS COUNTRIES,
               (SELECT COUNT(*) FROM APT_ACTIVITY)              AS ACTIVITIES
    """)
    stats = cur.fetchone()
    cur.close()
    conn.close()
    return render_template("home.html", upcoming=upcoming, stats=stats)

@app.route("/test-db")
def test_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM APT_TRIP")
    count = cur.fetchone()[0]
    cur.close()
    conn.close()
    return f"Connected! There are {count} trips."

@app.route("/trips")
def trips():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT t.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, t.END_DATETIME,
               s.SHIP_NAME,
               sp.PORT_NAME AS START_PORT, sp.CITY AS START_CITY,
               ep.PORT_NAME AS END_PORT,   ep.CITY AS END_CITY,
               (SELECT GROUP_CONCAT(CONCAT(p.CITY, ' ', p.PORT_NAME, ' ', p.COUNTRY) SEPARATOR ' ')
                  FROM APT_PORT_STOP ps JOIN APT_PORT p ON ps.PORT_ID = p.PORT_ID
                 WHERE ps.TRIP_ID = t.TRIP_ID) AS STOP_SEARCH
        FROM APT_TRIP t
        JOIN APT_SHIP s  ON t.SHIP_ID = s.SHIP_ID
        JOIN APT_PORT sp ON t.START_PORT_ID = sp.PORT_ID
        JOIN APT_PORT ep ON t.END_PORT_ID   = ep.PORT_ID
        WHERE t.START_DATETIME > NOW() + INTERVAL 3 DAY   -- only trips still open for booking
        ORDER BY t.START_DATETIME
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("trips.html", trips=rows)


@app.route("/trips/<int:trip_id>")
def trip_detail(trip_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)

    # 1. The trip itself
    cur.execute("""
        SELECT t.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, t.END_DATETIME,
               s.SHIP_NAME,
               sp.PORT_NAME AS START_PORT, sp.CITY AS START_CITY,
               ep.PORT_NAME AS END_PORT,   ep.CITY AS END_CITY,
               (t.START_DATETIME > NOW() + INTERVAL 3 DAY) AS CAN_BOOK
        FROM APT_TRIP t
        JOIN APT_SHIP s  ON t.SHIP_ID = s.SHIP_ID
        JOIN APT_PORT sp ON t.START_PORT_ID = sp.PORT_ID
        JOIN APT_PORT ep ON t.END_PORT_ID   = ep.PORT_ID
        WHERE t.TRIP_ID = %s
    """, (trip_id,))
    trip = cur.fetchone()
    if trip is None:
        cur.close()
        conn.close()
        abort(404)

    # 2. Port stops
    cur.execute("""
        SELECT ps.STOP_SEQ, p.PORT_NAME, p.CITY, p.COUNTRY,
               ps.ARRIVAL_DATETIME, ps.DEPARTURE_DATETIME
        FROM APT_PORT_STOP ps
        JOIN APT_PORT p ON ps.PORT_ID = p.PORT_ID
        WHERE ps.TRIP_ID = %s
        ORDER BY ps.STOP_SEQ
    """, (trip_id,))
    stops = cur.fetchall()

    # 3. Available rooms (GROUP_ID IS NULL = not booked yet)
    cur.execute("""
        SELECT st.ROOM_NO, st.DECK_NO, st.ROOM_LOCATION,
               ty.TYPE_NAME, ty.NUM_BEDS, ty.NUM_BATHROOMS, ty.SIZE_SQFT,
               ts.PRICE_PER_NIGHT
        FROM APT_TRIP_STATEROOM ts
        JOIN APT_STATEROOM st      ON ts.STATEROOM_ID = st.STATEROOM_ID
        JOIN APT_STATEROOM_TYPE ty ON st.TYPE_ID = ty.TYPE_ID
        WHERE ts.TRIP_ID = %s
          AND ts.GROUP_ID IS NULL
        ORDER BY ts.PRICE_PER_NIGHT
    """, (trip_id,))
    rooms = cur.fetchall()

    cur.close()
    conn.close()
    return render_template("trip_detail.html", trip=trip, stops=stops, rooms=rooms)

@app.route("/preview")
def preview():
    return render_template("home.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT USER_ID, USERNAME, PASSWORD_HASH, USER_ROLE, CUSTOMER_ID, EMPLOYEE_ID
            FROM APT_USER
            WHERE USERNAME = %s AND IS_ACTIVE = 1
        """, (username,))
        user = cur.fetchone()

        if user and bcrypt.checkpw(password.encode(), user["PASSWORD_HASH"].encode()):
            session.clear()
            session["user_id"] = user["USER_ID"]
            session["username"] = user["USERNAME"]
            session["role"] = user["USER_ROLE"]
            session["customer_id"] = user["CUSTOMER_ID"]
            session["employee_id"] = user["EMPLOYEE_ID"]

            cur.execute("UPDATE APT_USER SET LAST_LOGIN = NOW() WHERE USER_ID = %s",
                        (user["USER_ID"],))
            conn.commit()
            cur.close()
            conn.close()
            flash(f"Welcome back, {user['USERNAME']}!", "success")
            # Customers land on My trips; staff and the owner on their home page
            if user["USER_ROLE"] == "customer":
                return redirect(url_for("my_dashboard"))
            return redirect(url_for("home"))

        cur.close()
        conn.close()
        flash("Invalid username or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        first = request.form.get("first_name", "").strip()
        last = request.form.get("last_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        # 1. Check the form
        error = None
        if not (first and last and email and username and password):
            error = "Please fill in all required fields."
        elif not USERNAME_RE.fullmatch(username):
            error = "Username must be 3–30 characters: letters, numbers, dots or underscores."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif password != confirm:
            error = "Passwords don't match."
        if error:
            flash(error, "error")
            return render_template("register.html")

        conn = get_db()
        cur = conn.cursor(dictionary=True)

        # 2. Username taken? Show suggestions
        cur.execute("SELECT 1 FROM APT_USER WHERE USERNAME = %s", (username,))
        if cur.fetchone():
            suggestions = suggest_usernames(cur, first, last, username)
            cur.close()
            conn.close()
            flash("That username is already taken.", "error")
            return render_template("register.html", suggestions=suggestions)

        # 3. Hash the password and create the account
        pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        try:
            cur.callproc("APT_REGISTER_CUSTOMER",
                         (first, last, email, phone, username, pw_hash, 0))
            conn.commit()
        except mysql.connector.Error as err:
            conn.rollback()
            cur.close()
            conn.close()
            # 45000 = a friendly message from Aditya's procedure (e.g. email already used)
            flash(err.msg if err.sqlstate == "45000" else "Could not create your account. Please try again.", "error")
            return render_template("register.html")

        cur.close()
        conn.close()
        flash("Account created! Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/my")
@role_required("customer")
def my_dashboard():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT v.GROUP_ID, v.TRIP_ID, v.TRIP_NAME, v.START_DATETIME, v.END_DATETIME,
               v.SHIP_NAME, v.PASSENGERS, v.ROOMS_BOOKED, v.ROOM_NUMBERS,
               v.TOTAL_COST, v.TOTAL_PAID, v.BALANCE_DUE,
               (SELECT COALESCE(SUM(ty.NUM_BEDS), 0)
                  FROM APT_TRIP_STATEROOM ts
                  JOIN APT_STATEROOM st      ON ts.STATEROOM_ID = st.STATEROOM_ID
                  JOIN APT_STATEROOM_TYPE ty ON st.TYPE_ID = ty.TYPE_ID
                 WHERE ts.GROUP_ID = v.GROUP_ID) AS BEDS_HAVE,
               (SELECT COUNT(*) FROM APT_PASSENGER p
                 WHERE p.GROUP_ID = v.GROUP_ID
                   AND TIMESTAMPDIFF(YEAR, p.BIRTH_DATE, v.START_DATETIME) >= 5) AS BEDS_NEEDED
        FROM APT_BOOKING_SUMMARY_V v
        WHERE v.CUSTOMER_ID = %s
          AND v.BOOKING_STATUS = 'ACTIVE'
          AND v.START_DATETIME > NOW()
        ORDER BY v.START_DATETIME
    """, (session["customer_id"],))
    bookings = cur.fetchall()
    for b in bookings:
        b["STATUS"], b["STATUS_NOTE"] = booking_status(b, b["BEDS_NEEDED"], b["BEDS_HAVE"])
    cur.close()
    conn.close()
    return render_template("my_dashboard.html", bookings=bookings)


@app.route("/trips/<int:trip_id>/book", methods=["GET", "POST"])
@role_required("customer")
def book_trip(trip_id):
    if request.method == "POST":
        group_type = request.form.get("group_type")
        if group_type not in ("Family", "Friends", "Individual"):
            flash("Please choose a booking type.", "error")
            return redirect(url_for("book_trip", trip_id=trip_id))

        result, error = run_proc("APT_CREATE_BOOKING",
                                 (session["customer_id"], trip_id, group_type, 0))
        if error:
            flash(error, "error")
            return redirect(url_for("trip_detail", trip_id=trip_id))

        group_id = result[-1]
        flash(f"Booking #{group_id} created! Now add your passengers.", "success")
        return redirect(url_for("booking_detail", group_id=group_id))

    # GET: show the form, with the trip name on top
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT TRIP_ID, TRIP_NAME, START_DATETIME, "
                "(START_DATETIME > NOW() + INTERVAL 3 DAY) AS CAN_BOOK FROM APT_TRIP WHERE TRIP_ID = %s",
                (trip_id,))
    trip = cur.fetchone()
    cur.close()
    conn.close()
    if trip is None:
        abort(404)
    if not trip["CAN_BOOK"]:
        flash("Bookings for this trip are closed (they close 3 days before sailing).", "error")
        return redirect(url_for("trip_detail", trip_id=trip_id))
    return render_template("book_trip.html", trip=trip)

@app.route("/bookings/<int:group_id>")
@role_required("customer")
def booking_detail(group_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)

    # 1. The booking - only if it belongs to the logged-in customer
    cur.execute("""
        SELECT * FROM APT_BOOKING_SUMMARY_V
        WHERE GROUP_ID = %s AND CUSTOMER_ID = %s
    """, (group_id, session["customer_id"]))
    booking = cur.fetchone()
    if booking is None:
        cur.close()
        conn.close()
        abort(404)

    # 2. Passengers, with their age on the day the trip starts
    cur.execute("""
        SELECT PASSENGER_ID, FIRST_NAME, LAST_NAME, BIRTH_DATE, GENDER,
               TIMESTAMPDIFF(YEAR, BIRTH_DATE, %s) AS AGE
        FROM APT_PASSENGER
        WHERE GROUP_ID = %s
        ORDER BY PASSENGER_ID
    """, (booking["START_DATETIME"], group_id))
    passengers = cur.fetchall()

    # 3. Rooms this booking already has
    cur.execute("""
        SELECT st.STATEROOM_ID, st.ROOM_NO, st.DECK_NO, ty.TYPE_NAME, ty.NUM_BEDS, ts.PRICE_PER_NIGHT
        FROM APT_TRIP_STATEROOM ts
        JOIN APT_STATEROOM st      ON ts.STATEROOM_ID = st.STATEROOM_ID
        JOIN APT_STATEROOM_TYPE ty ON st.TYPE_ID = ty.TYPE_ID
        WHERE ts.GROUP_ID = %s
    """, (group_id,))
    my_rooms = cur.fetchall()

    # 4. Rooms still free on this trip
    cur.execute("""
        SELECT st.STATEROOM_ID, st.ROOM_NO, st.DECK_NO, st.ROOM_LOCATION,
               ty.TYPE_NAME, ty.NUM_BEDS, ts.PRICE_PER_NIGHT
        FROM APT_TRIP_STATEROOM ts
        JOIN APT_STATEROOM st      ON ts.STATEROOM_ID = st.STATEROOM_ID
        JOIN APT_STATEROOM_TYPE ty ON st.TYPE_ID = ty.TYPE_ID
        WHERE ts.TRIP_ID = %s AND ts.GROUP_ID IS NULL
        ORDER BY ts.PRICE_PER_NIGHT
    """, (booking["TRIP_ID"],))
    free_rooms = cur.fetchall()

    cur.close()
    conn.close()

    # Beds: children under 5 don't need a bed (Part 1, Assumption 11)
    beds_needed = sum(1 for p in passengers if p["AGE"] >= 5)
    beds_have = sum(r["NUM_BEDS"] for r in my_rooms)

    status, status_note = booking_status(booking, beds_needed, beds_have)

    return render_template("booking_detail.html", booking=booking, passengers=passengers,
                           status=status, status_note=status_note,
                           my_rooms=my_rooms, free_rooms=free_rooms,
                           beds_needed=beds_needed, beds_have=beds_have)

@app.route("/bookings/<int:group_id>/passengers", methods=["POST"])
@role_required("customer")
def add_passenger(group_id):
    # Make sure this booking belongs to the logged-in customer
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM APT_PASSENGER_GROUP WHERE GROUP_ID = %s AND CUSTOMER_ID = %s",
                (group_id, session["customer_id"]))
    mine = cur.fetchone()
    cur.close()
    conn.close()
    if not mine:
        abort(404)

    f = request.form
    if f.get("gender") not in ("Male", "Female", "Other"):
        flash("Please choose a gender.", "error")
        return redirect(url_for("booking_detail", group_id=group_id))

    result, error = run_proc("APT_ADD_PASSENGER", (
        group_id,
        f.get("first_name", "").strip(), f.get("last_name", "").strip(),
        f.get("birth_date"), f.get("gender"), f.get("nationality", "").strip(),
        f.get("email", "").strip(), f.get("phone", "").strip(),
        f.get("street_address", "").strip(), f.get("city", "").strip(),
        f.get("state_province", "").strip(), f.get("country", "").strip(),
        f.get("postal_code", "").strip(),
        0))

    if error:
        flash(error, "error")
    else:
        flash("Passenger added.", "success")
    return redirect(url_for("booking_detail", group_id=group_id))

@app.route("/bookings/<int:group_id>/rooms", methods=["POST"])
@role_required("customer")
def book_room(group_id):
    # Make sure this booking belongs to the logged-in customer
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM APT_PASSENGER_GROUP WHERE GROUP_ID = %s AND CUSTOMER_ID = %s",
                (group_id, session["customer_id"]))
    mine = cur.fetchone()
    cur.close()
    conn.close()
    if not mine:
        abort(404)

    stateroom_id = request.form.get("stateroom_id", type=int)
    if not stateroom_id:
        abort(400)

    result, error = run_proc("APT_BOOK_ROOM", (group_id, stateroom_id))
    if error:
        flash(error, "error")
    else:
        flash("Room booked!", "success")
    return redirect(url_for("booking_detail", group_id=group_id))

def get_my_passenger(cur, group_id, passenger_id):
    """Return the passenger only if it's in this customer's booking,
    plus whether the booking can still be changed."""
    cur.execute("""
        SELECT p.*, t.START_DATETIME,
               (SELECT COUNT(*) FROM APT_PASSENGER_PACKAGE pp
                 WHERE pp.PASSENGER_ID = p.PASSENGER_ID) AS PACKAGES,
               (g.BOOKING_STATUS = 'ACTIVE' AND t.START_DATETIME > NOW() + INTERVAL 3 DAY) AS CAN_CHANGE
        FROM APT_PASSENGER p
        JOIN APT_PASSENGER_GROUP g ON p.GROUP_ID = g.GROUP_ID
        JOIN APT_TRIP t            ON g.TRIP_ID = t.TRIP_ID
        WHERE p.PASSENGER_ID = %s AND p.GROUP_ID = %s AND g.CUSTOMER_ID = %s
    """, (passenger_id, group_id, session["customer_id"]))
    return cur.fetchone()

@app.route("/bookings/<int:group_id>/passengers/<int:passenger_id>/edit", methods=["GET", "POST"])
@role_required("customer")
def edit_passenger(group_id, passenger_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    p = get_my_passenger(cur, group_id, passenger_id)
    if p is None:
        cur.close()
        conn.close()
        abort(404)
    if not p["CAN_CHANGE"]:
        cur.close()
        conn.close()
        flash("This booking can no longer be changed (it starts within 3 days or was cancelled).", "error")
        return redirect(url_for("booking_detail", group_id=group_id))

    if request.method == "POST":
        f = request.form
        birth_date = f.get("birth_date")
        try:
            bd = date.fromisoformat(birth_date or "")
        except ValueError:
            bd = None

        if bd is None or bd > date.today():
            error = "Please enter a valid birth date (not in the future)."
        elif f.get("gender") not in ("Male", "Female", "Other"):
            error = "Please choose a gender."
        elif p["PACKAGES"] and birth_date != p["BIRTH_DATE"].isoformat():
            error = "Birth date can't change once packages are bought (packages have age rules)."
        elif not (f.get("first_name", "").strip() and f.get("last_name", "").strip()):
            error = "Name is required."
        else:
            error = None

        if error is None:
            try:
                cur.execute("""
                    UPDATE APT_PASSENGER
                       SET FIRST_NAME = %s, LAST_NAME = %s, BIRTH_DATE = %s, GENDER = %s,
                           NATIONALITY = %s, EMAIL = NULLIF(%s, ''), PHONE = NULLIF(%s, ''),
                           STREET_ADDRESS = %s, CITY = %s, STATE_PROVINCE = NULLIF(%s, ''),
                           COUNTRY = %s, POSTAL_CODE = NULLIF(%s, '')
                     WHERE PASSENGER_ID = %s
                """, (f.get("first_name", "").strip(), f.get("last_name", "").strip(),
                      birth_date, f.get("gender"), f.get("nationality", "").strip(),
                      f.get("email", "").strip(), f.get("phone", "").strip(),
                      f.get("street_address", "").strip(), f.get("city", "").strip(),
                      f.get("state_province", "").strip(), f.get("country", "").strip(),
                      f.get("postal_code", "").strip(), passenger_id))
                conn.commit()
                cur.close()
                conn.close()
                flash("Passenger updated.", "success")
                return redirect(url_for("booking_detail", group_id=group_id))
            except mysql.connector.Error:
                conn.rollback()
                error = "Could not save. Please check the details and try again."
        flash(error, "error")

    cur.close()
    conn.close()
    return render_template("edit_passenger.html", p=p, group_id=group_id)

@app.route("/bookings/<int:group_id>/passengers/<int:passenger_id>/delete", methods=["POST"])
@role_required("customer")
def delete_passenger(group_id, passenger_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    p = get_my_passenger(cur, group_id, passenger_id)
    if p is None:
        cur.close()
        conn.close()
        abort(404)

    if not p["CAN_CHANGE"]:
        flash("This booking can no longer be changed (it starts within 3 days or was cancelled).", "error")
    else:
        try:
            # one transaction: remove their packages first, then the passenger
            cur.execute("DELETE FROM APT_PASSENGER_PACKAGE WHERE PASSENGER_ID = %s", (passenger_id,))
            cur.execute("DELETE FROM APT_PASSENGER WHERE PASSENGER_ID = %s", (passenger_id,))
            conn.commit()
            flash(f"{p['FIRST_NAME']} was removed from the booking.", "success")
        except mysql.connector.Error:
            conn.rollback()
            flash("Could not remove the passenger. Please try again.", "error")

    cur.close()
    conn.close()
    return redirect(url_for("booking_detail", group_id=group_id))

PAYMENT_METHODS = ("Credit Card", "Debit Card", "PayPal", "Bank Transfer")

@app.route("/bookings/<int:group_id>/pay", methods=["GET", "POST"])
@role_required("customer")
def pay(group_id):
    # The booking - only if it belongs to the logged-in customer
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT * FROM APT_BOOKING_SUMMARY_V
        WHERE GROUP_ID = %s AND CUSTOMER_ID = %s
    """, (group_id, session["customer_id"]))
    booking = cur.fetchone()
    cur.close()
    conn.close()
    if booking is None:
        abort(404)

    if request.method == "POST":
        method = request.form.get("method")
        try:
            amount = Decimal(request.form.get("amount", "")).quantize(Decimal("0.01"))
        except InvalidOperation:
            amount = None

        if method not in PAYMENT_METHODS:
            flash("Please choose a payment method.", "error")
        elif amount is None or amount <= 0:
            flash("Please enter an amount greater than $0.", "error")
        else:
            result, error = run_proc("APT_MAKE_PAYMENT", (group_id, amount, method, 0))
            if error:
                flash(error, "error")
            else:
                flash(f"Payment of ${amount} received. Thank you!", "success")
                return redirect(url_for("booking_detail", group_id=group_id))
        return redirect(url_for("pay", group_id=group_id))

    return render_template("pay.html", booking=booking, methods=PAYMENT_METHODS)


@app.route("/bookings/<int:group_id>/rooms/<int:stateroom_id>/remove", methods=["POST"])
@role_required("customer")
def remove_room(group_id, stateroom_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    error = None
    conn.start_transaction()

    # 1. Lock this customer's booking so a payment can't happen at the same moment
    cur.execute("""
        SELECT (g.BOOKING_STATUS = 'ACTIVE' AND t.START_DATETIME > NOW() + INTERVAL 3 DAY) AS CAN_CHANGE
        FROM APT_PASSENGER_GROUP g
        JOIN APT_TRIP t ON g.TRIP_ID = t.TRIP_ID
        WHERE g.GROUP_ID = %s AND g.CUSTOMER_ID = %s
        FOR UPDATE
    """, (group_id, session["customer_id"]))
    g = cur.fetchone()
    if g is None:
        conn.rollback()
        cur.close()
        conn.close()
        abort(404)

    if not g["CAN_CHANGE"]:
        error = "This booking can no longer be changed (it starts within 3 days or was cancelled)."
    else:
        # 2. The room must be part of this booking
        cur.execute("""
            SELECT PRICE_PER_NIGHT FROM APT_TRIP_STATEROOM
            WHERE GROUP_ID = %s AND STATEROOM_ID = %s
            FOR UPDATE
        """, (group_id, stateroom_id))
        room = cur.fetchone()
        if room is None:
            error = "That room isn't part of this booking."
        else:
            # 3. Don't let the customer end up having paid more than the new total
            cur.execute("SELECT TOTAL_COST, TOTAL_PAID, NIGHTS FROM APT_BOOKING_SUMMARY_V WHERE GROUP_ID = %s",
                        (group_id,))
            v = cur.fetchone()
            new_total = v["TOTAL_COST"] - room["PRICE_PER_NIGHT"] * v["NIGHTS"]
            if new_total < v["TOTAL_PAID"]:
                error = "Removing this room would leave you overpaid. Please contact us for a refund."
            else:
                # 4. Free the room for other customers
                cur.execute("UPDATE APT_TRIP_STATEROOM SET GROUP_ID = NULL WHERE GROUP_ID = %s AND STATEROOM_ID = %s",
                            (group_id, stateroom_id))

    if error:
        conn.rollback()
        flash(error, "error")
    else:
        conn.commit()
        flash("Room removed.", "success")
    cur.close()
    conn.close()
    return redirect(url_for("booking_detail", group_id=group_id))


@app.route("/bookings/<int:group_id>/type", methods=["POST"])
@role_required("customer")
def change_group_type(group_id):
    new_type = request.form.get("group_type")
    if new_type not in ("Family", "Friends", "Individual"):
        abort(400)

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    conn.start_transaction()
    # Lock the booking so nobody adds a passenger while we change the type
    cur.execute("""
        SELECT (g.BOOKING_STATUS = 'ACTIVE' AND t.START_DATETIME > NOW() + INTERVAL 3 DAY) AS CAN_CHANGE,
               (SELECT COUNT(*) FROM APT_PASSENGER p WHERE p.GROUP_ID = g.GROUP_ID) AS PAX
        FROM APT_PASSENGER_GROUP g
        JOIN APT_TRIP t ON g.TRIP_ID = t.TRIP_ID
        WHERE g.GROUP_ID = %s AND g.CUSTOMER_ID = %s
        FOR UPDATE
    """, (group_id, session["customer_id"]))
    g = cur.fetchone()
    if g is None:
        conn.rollback()
        cur.close()
        conn.close()
        abort(404)

    if not g["CAN_CHANGE"]:
        error = "This booking can no longer be changed (it starts within 3 days or was cancelled)."
    elif new_type == "Individual" and g["PAX"] > 1:
        error = "An Individual booking can have only one passenger. Remove the others first."
    else:
        error = None
        cur.execute("UPDATE APT_PASSENGER_GROUP SET GROUP_TYPE = %s WHERE GROUP_ID = %s",
                    (new_type, group_id))

    if error:
        conn.rollback()
        flash(error, "error")
    else:
        conn.commit()
        flash(f"Booking changed to {new_type}. You can now add more passengers.", "success")
    cur.close()
    conn.close()
    return redirect(url_for("booking_detail", group_id=group_id))


# ---------------------------------------------------------------------------
# Customer pages 8, 10, 11, 12 (Prachi): buy packages, my bookings,
# my payments, my profile. Every query is limited to session["customer_id"].
# ---------------------------------------------------------------------------

@app.route("/bookings/<int:group_id>/packages", methods=["GET", "POST"])
@role_required("customer")
def buy_packages(group_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)

    # The booking - only if it belongs to the logged-in customer
    cur.execute("""
        SELECT v.*, (v.BOOKING_STATUS = 'ACTIVE' AND v.START_DATETIME > NOW() + INTERVAL 3 DAY) AS CAN_CHANGE
        FROM APT_BOOKING_SUMMARY_V v
        WHERE v.GROUP_ID = %s AND v.CUSTOMER_ID = %s
    """, (group_id, session["customer_id"]))
    booking = cur.fetchone()
    if booking is None:
        cur.close()
        conn.close()
        abort(404)

    if request.method == "POST":
        cur.close()
        conn.close()
        passenger_id = request.form.get("passenger_id", type=int)
        package_id = request.form.get("package_id", type=int)
        if not booking["CAN_CHANGE"]:
            flash("This booking can no longer be changed (it starts within 3 days or was cancelled).", "error")
        elif not (passenger_id and package_id):
            flash("Please choose a passenger and a package.", "error")
        else:
            # The passenger must be in this booking
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM APT_PASSENGER WHERE PASSENGER_ID = %s AND GROUP_ID = %s",
                        (passenger_id, group_id))
            ok = cur.fetchone()
            cur.close()
            conn.close()
            if not ok:
                abort(404)
            result, error = run_proc("APT_BUY_PACKAGE", (passenger_id, package_id))
            if error:
                flash(error, "error")
            else:
                flash("Package added. It's included in your balance due.", "success")
        return redirect(url_for("buy_packages", group_id=group_id))

    # Passengers with their age on the day the trip starts
    cur.execute("""
        SELECT PASSENGER_ID, FIRST_NAME, LAST_NAME,
               TIMESTAMPDIFF(YEAR, BIRTH_DATE, DATE(%s)) AS AGE
        FROM APT_PASSENGER
        WHERE GROUP_ID = %s
        ORDER BY PASSENGER_ID
    """, (booking["START_DATETIME"], group_id))
    passengers = cur.fetchall()

    cur.execute("SELECT * FROM APT_PACKAGE ORDER BY PRICE_BASIS, PRICE")
    packages = cur.fetchall()
    for k in packages:
        nights = booking["NIGHTS"] or 0
        k["TRIP_PRICE"] = k["PRICE"] * nights if k["PRICE_BASIS"] == "PER_NIGHT" else k["PRICE"]

    # Which packages each passenger already has
    cur.execute("""
        SELECT pp.PASSENGER_ID, pp.PACKAGE_ID, pp.PURCHASE_DATE
        FROM APT_PASSENGER_PACKAGE pp
        JOIN APT_PASSENGER p ON pp.PASSENGER_ID = p.PASSENGER_ID
        WHERE p.GROUP_ID = %s
    """, (group_id,))
    owned = {}
    for r in cur.fetchall():
        owned.setdefault(r["PASSENGER_ID"], set()).add(r["PACKAGE_ID"])

    cur.close()
    conn.close()
    return render_template("buy_packages.html", booking=booking, passengers=passengers,
                           packages=packages, owned=owned)


@app.route("/my/bookings")
@role_required("customer")
def my_bookings():
    show = request.args.get("show", "upcoming")
    if show not in ("upcoming", "past", "cancelled", "all"):
        show = "upcoming"

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT v.GROUP_ID, v.GROUP_TYPE, v.BOOKING_STATUS, v.TRIP_ID, v.TRIP_NAME,
               v.START_DATETIME, v.END_DATETIME, v.NIGHTS, v.SHIP_NAME,
               v.START_PORT, v.END_PORT, v.PASSENGERS, v.ROOMS_BOOKED, v.ROOM_NUMBERS,
               v.TOTAL_COST, v.TOTAL_PAID, v.BALANCE_DUE,
               (SELECT COALESCE(SUM(ty.NUM_BEDS), 0)
                  FROM APT_TRIP_STATEROOM ts
                  JOIN APT_STATEROOM st      ON ts.STATEROOM_ID = st.STATEROOM_ID
                  JOIN APT_STATEROOM_TYPE ty ON st.TYPE_ID = ty.TYPE_ID
                 WHERE ts.GROUP_ID = v.GROUP_ID) AS BEDS_HAVE,
               (SELECT COUNT(*) FROM APT_PASSENGER p
                 WHERE p.GROUP_ID = v.GROUP_ID
                   AND TIMESTAMPDIFF(YEAR, p.BIRTH_DATE, v.START_DATETIME) >= 5) AS BEDS_NEEDED
        FROM APT_BOOKING_SUMMARY_V v
        WHERE v.CUSTOMER_ID = %s
        ORDER BY v.START_DATETIME DESC
    """, (session["customer_id"],))
    rows = cur.fetchall()
    cur.close()
    conn.close()

    now = date.today()
    counts = {"upcoming": 0, "past": 0, "cancelled": 0, "all": len(rows)}
    for b in rows:
        if b["BOOKING_STATUS"] == "CANCELLED":
            b["WHEN"] = "cancelled"
            b["STATUS"], b["STATUS_NOTE"] = "Cancelled", ""
        else:
            b["WHEN"] = "upcoming" if b["START_DATETIME"].date() >= now else "past"
            b["STATUS"], b["STATUS_NOTE"] = booking_status(b, b["BEDS_NEEDED"], b["BEDS_HAVE"])
        counts[b["WHEN"]] += 1

    bookings = rows if show == "all" else [b for b in rows if b["WHEN"] == show]
    if show == "upcoming":
        bookings.reverse()  # soonest first
    return render_template("my_bookings.html", bookings=bookings, show=show, counts=counts)


@app.route("/my/payments")
@role_required("customer")
def my_payments():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT pay.PAYMENT_ID, pay.PAYMENT_DATE, pay.AMOUNT_USD, pay.PAYMENT_METHOD,
               pay.PAYMENT_STATUS, pay.GROUP_ID, t.TRIP_NAME, t.TRIP_ID, t.START_DATETIME
        FROM APT_PAYMENT pay
        JOIN APT_PASSENGER_GROUP g ON pay.GROUP_ID = g.GROUP_ID
        JOIN APT_TRIP t            ON g.TRIP_ID = t.TRIP_ID
        WHERE g.CUSTOMER_ID = %s
        ORDER BY pay.PAYMENT_DATE DESC, pay.PAYMENT_ID DESC
    """, (session["customer_id"],))
    payments = cur.fetchall()

    # Bookings that still owe money, for the "Pay now" shortcuts
    cur.execute("""
        SELECT GROUP_ID, TRIP_NAME, TRIP_ID, BALANCE_DUE
        FROM APT_BOOKING_SUMMARY_V
        WHERE CUSTOMER_ID = %s AND BOOKING_STATUS = 'ACTIVE'
          AND START_DATETIME > NOW() AND BALANCE_DUE > 0
        ORDER BY START_DATETIME
    """, (session["customer_id"],))
    due = cur.fetchall()
    cur.close()
    conn.close()

    total_paid = sum(p["AMOUNT_USD"] for p in payments if p["PAYMENT_STATUS"] != "REFUNDED")
    total_refunded = sum(p["AMOUNT_USD"] for p in payments if p["PAYMENT_STATUS"] == "REFUNDED")
    total_due = sum(b["BALANCE_DUE"] for b in due)
    return render_template("my_payments.html", payments=payments, due=due,
                           total_paid=total_paid, total_refunded=total_refunded, total_due=total_due)


EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

@app.route("/my/profile", methods=["GET", "POST"])
@role_required("customer")
def my_profile():
    conn = get_db()
    cur = conn.cursor(dictionary=True)

    if request.method == "POST":
        f = request.form
        action = f.get("action")

        if action == "details":
            first = f.get("first_name", "").strip()
            last = f.get("last_name", "").strip()
            email = f.get("email", "").strip().lower()
            phone = f.get("phone", "").strip()
            if not (first and last and email):
                flash("First name, last name and email are required.", "error")
            elif len(first) > 30 or len(last) > 30 or len(email) > 60 or len(phone) > 20:
                flash("One of the fields is too long.", "error")
            elif not EMAIL_RE.fullmatch(email):
                flash("Please enter a valid email address.", "error")
            else:
                try:
                    cur.execute("""
                        UPDATE APT_CUSTOMER
                           SET FIRST_NAME = %s, LAST_NAME = %s, EMAIL = %s, PHONE = NULLIF(%s, '')
                         WHERE CUSTOMER_ID = %s
                    """, (first, last, email, phone, session["customer_id"]))
                    conn.commit()
                    flash("Your details were saved.", "success")
                except mysql.connector.IntegrityError:
                    conn.rollback()
                    flash("That email is already used by another account.", "error")

        elif action == "password":
            current = f.get("current_password", "")
            new = f.get("new_password", "")
            confirm = f.get("confirm_password", "")
            cur.execute("SELECT PASSWORD_HASH FROM APT_USER WHERE USER_ID = %s", (session["user_id"],))
            u = cur.fetchone()
            if not (u and bcrypt.checkpw(current.encode(), u["PASSWORD_HASH"].encode())):
                flash("Your current password is not correct.", "error")
            elif len(new) < 8:
                flash("New password must be at least 8 characters.", "error")
            elif new != confirm:
                flash("New passwords don't match.", "error")
            else:
                pw_hash = bcrypt.hashpw(new.encode(), bcrypt.gensalt()).decode()
                cur.execute("UPDATE APT_USER SET PASSWORD_HASH = %s WHERE USER_ID = %s",
                            (pw_hash, session["user_id"]))
                conn.commit()
                flash("Password changed.", "success")

        cur.close()
        conn.close()
        return redirect(url_for("my_profile"))

    cur.execute("""
        SELECT c.FIRST_NAME, c.LAST_NAME, c.EMAIL, c.PHONE, c.CREATED_AT,
               u.USERNAME, u.LAST_LOGIN,
               (SELECT COUNT(*) FROM APT_PASSENGER_GROUP g
                 WHERE g.CUSTOMER_ID = c.CUSTOMER_ID AND g.BOOKING_STATUS = 'ACTIVE') AS BOOKINGS
        FROM APT_CUSTOMER c
        JOIN APT_USER u ON u.CUSTOMER_ID = c.CUSTOMER_ID
        WHERE c.CUSTOMER_ID = %s
    """, (session["customer_id"],))
    me = cur.fetchone()
    cur.close()
    conn.close()
    if me is None:
        abort(404)
    return render_template("my_profile.html", me=me)


# ---------------------------------------------------------------------------
# Employee pages 14-20 (Prachi): manage trips, ports, ships, rooms,
# room prices, packages, restaurants and activities. Employees only (the owner view is read-only).
#
# Ports, ships, room types, staterooms, packages, restaurants and activities share one generic
# list / add / edit / delete page, described by STAFF_ENTITIES below.
# Table and column names come only from this dict, never from the user;
# every value the user types is passed to MySQL as a %s parameter.
# ---------------------------------------------------------------------------

def field(name, label, kind="text", required=True, maxlen=None, min=None, max=None,
          step=None, options=None, help=None, link=None):
    # kind "time": an HH:MM box, stored as the Part 1 HHMM integer (7:00 -> 700).
    # kind "multi": checkboxes stored in a link table; link = (table, this row's FK column, chosen value column).
    return dict(name=name, label=label, kind=kind, required=required, maxlen=maxlen,
                min=min, max=max, step=step, options=options, help=help, link=link)


def check_stateroom(cur, values, row_id):
    """Extra rules for a stateroom: deck exists on the ship, room number unique on that ship."""
    cur.execute("SELECT TOTAL_DECKS FROM APT_SHIP WHERE SHIP_ID = %s", (values["SHIP_ID"],))
    ship = cur.fetchone()
    if ship and values["DECK_NO"] > ship["TOTAL_DECKS"]:
        return f"That ship only has {ship['TOTAL_DECKS']} decks."
    cur.execute("SELECT 1 FROM APT_STATEROOM WHERE SHIP_ID = %s AND ROOM_NO = %s AND STATEROOM_ID <> %s",
                (values["SHIP_ID"], values["ROOM_NO"], row_id or 0))
    if cur.fetchone():
        return f"Room {values['ROOM_NO']} already exists on that ship."
    return None


def check_restaurant(cur, values, row_id):
    if values["CLOSE_TIME"] <= values["OPEN_TIME"]:
        return "Closing time must be later than opening time."
    return None


STAFF_ENTITIES = {
    "ports": dict(
        page=15, title="Ports", one="port", table="APT_PORT", pk="PORT_ID",
        intro="Ports where trips start, stop and end.",
        order="x.COUNTRY, x.CITY, x.PORT_NAME",
        search=["PORT_NAME", "CITY", "COUNTRY", "NEAREST_AIRPORT"],
        extra={"TRIPS": """(SELECT COUNT(*) FROM APT_TRIP t WHERE x.PORT_ID IN (t.START_PORT_ID, t.END_PORT_ID))
                         + (SELECT COUNT(*) FROM APT_PORT_STOP s WHERE s.PORT_ID = x.PORT_ID)"""},
        columns=[("PORT_NAME", "Port"), ("CITY", "City"), ("COUNTRY", "Country"),
                 ("NEAREST_AIRPORT", "Nearest airport"), ("PARKING_SPOTS", "Parking"), ("TRIPS", "Used by trips")],
        in_use=["TRIPS"], in_use_msg="it's used by trips",
        fields=[
            field("PORT_NAME", "Port name", maxlen=50),
            field("STREET_ADDRESS", "Street address", maxlen=100),
            field("CITY", "City", maxlen=40),
            field("STATE_PROVINCE", "State / province", required=False, maxlen=40),
            field("COUNTRY", "Country", maxlen=40),
            field("POSTAL_CODE", "Postal code", required=False, maxlen=10),
            field("NEAREST_AIRPORT", "Nearest airport", maxlen=60),
            field("PARKING_SPOTS", "Parking spots", kind="int", min=0, max=100000),
        ]),
    "ships": dict(
        page=16, title="Ships", one="ship", table="APT_SHIP", pk="SHIP_ID",
        intro="The CARE fleet. A ship's rooms are managed on the Rooms page.",
        order="x.SHIP_NAME",
        search=["SHIP_NAME"],
        extra={"ROOMS": "(SELECT COUNT(*) FROM APT_STATEROOM r WHERE r.SHIP_ID = x.SHIP_ID)",
               "TRIPS": "(SELECT COUNT(*) FROM APT_TRIP t WHERE t.SHIP_ID = x.SHIP_ID)"},
        columns=[("SHIP_NAME", "Ship"), ("TOTAL_DECKS", "Decks"), ("ROOMS", "Rooms"), ("TRIPS", "Trips")],
        in_use=["ROOMS", "TRIPS"], in_use_msg="it has rooms or trips",
        fields=[
            field("SHIP_NAME", "Ship name", maxlen=50),
            field("TOTAL_DECKS", "Number of decks", kind="int", min=1, max=25),
        ]),
    "room-types": dict(
        page=17, title="Room types", one="room type", table="APT_STATEROOM_TYPE", pk="TYPE_ID",
        intro="Kinds of stateroom. Beds decide how many guests aged 5+ a room sleeps.",
        order="x.SIZE_SQFT DESC",
        search=["TYPE_NAME"],
        extra={"ROOMS": "(SELECT COUNT(*) FROM APT_STATEROOM r WHERE r.TYPE_ID = x.TYPE_ID)"},
        columns=[("TYPE_NAME", "Type"), ("SIZE_SQFT", "Size (sq ft)"), ("NUM_BEDS", "Beds"),
                 ("NUM_BATHROOMS", "Bathrooms"), ("NUM_BALCONIES", "Balconies"), ("ROOMS", "Rooms")],
        in_use=["ROOMS"], in_use_msg="rooms use this type",
        fields=[
            field("TYPE_NAME", "Type name", maxlen=40),
            field("SIZE_SQFT", "Size (sq ft)", kind="int", min=1, max=10000),
            field("NUM_BEDS", "Beds", kind="int", min=1, max=10),
            field("NUM_BATHROOMS", "Bathrooms", kind="decimal", min=0.5, max=10, step=0.5,
                  help="Whole or half numbers, e.g. 1.5"),
            field("NUM_BALCONIES", "Balconies", kind="int", min=0, max=10),
        ]),
    "rooms": dict(
        page=17, title="Staterooms", one="stateroom", table="APT_STATEROOM", pk="STATEROOM_ID",
        intro="Every room on every ship. Prices are set per trip on the Room prices page.",
        order="SHIP_NAME, x.DECK_NO, x.ROOM_NO",
        search=["ROOM_NO"],
        filters=[("SHIP_ID", "Ship", "SELECT SHIP_ID, SHIP_NAME FROM APT_SHIP ORDER BY SHIP_NAME"),
                 ("TYPE_ID", "Type", "SELECT TYPE_ID, TYPE_NAME FROM APT_STATEROOM_TYPE ORDER BY TYPE_NAME")],
        extra={"SHIP_NAME": "(SELECT s.SHIP_NAME FROM APT_SHIP s WHERE s.SHIP_ID = x.SHIP_ID)",
               "TYPE_NAME": "(SELECT y.TYPE_NAME FROM APT_STATEROOM_TYPE y WHERE y.TYPE_ID = x.TYPE_ID)",
               "TRIPS": "(SELECT COUNT(*) FROM APT_TRIP_STATEROOM ts WHERE ts.STATEROOM_ID = x.STATEROOM_ID)"},
        columns=[("ROOM_NO", "Room"), ("SHIP_NAME", "Ship"), ("DECK_NO", "Deck"), ("TYPE_NAME", "Type"),
                 ("ROOM_LOCATION", "Location"), ("TRIPS", "On trips")],
        in_use=["TRIPS"], in_use_msg="it's offered on trips",
        locked_when_used=["SHIP_ID"],
        validate=check_stateroom,
        fields=[
            field("ROOM_NO", "Room number", maxlen=6),
            field("SHIP_ID", "Ship", kind="select",
                  options="SELECT SHIP_ID, SHIP_NAME FROM APT_SHIP ORDER BY SHIP_NAME"),
            field("DECK_NO", "Deck", kind="int", min=1, max=25),
            field("TYPE_ID", "Room type", kind="select",
                  options="SELECT TYPE_ID, TYPE_NAME FROM APT_STATEROOM_TYPE ORDER BY TYPE_NAME"),
            field("ROOM_LOCATION", "Location on the ship", kind="select",
                  options=[(v, v) for v in ("Forward", "After", "Left", "Right")]),
        ]),
    "packages": dict(
        page=19, title="Packages", one="package", table="APT_PACKAGE", pk="PACKAGE_ID",
        intro="Drink, internet, dining and other add-ons guests can buy.",
        order="x.PRICE_BASIS, x.PACKAGE_NAME",
        search=["PACKAGE_NAME"],
        extra={"SOLD": "(SELECT COUNT(*) FROM APT_PASSENGER_PACKAGE pp WHERE pp.PACKAGE_ID = x.PACKAGE_ID)"},
        columns=[("PACKAGE_NAME", "Package"), ("PRICE", "Price"), ("PRICE_BASIS", "Charged"),
                 ("MIN_AGE", "Min age"), ("SOLD", "Sold")],
        in_use=["SOLD"], in_use_msg="guests have bought it",
        # Booking totals are worked out from today's package price, so changing the
        # price of a package people already bought would change what they owe.
        locked_when_used=["PRICE", "PRICE_BASIS"],
        fields=[
            field("PACKAGE_NAME", "Package name", maxlen=50),
            field("PRICE", "Price (USD)", kind="decimal", min=0.01, max=99999.99, step=0.01),
            field("PRICE_BASIS", "Charged", kind="select",
                  options=[("PER_NIGHT", "Per night"), ("PER_TRIP", "Per trip")]),
            field("MIN_AGE", "Minimum age", kind="int", min=6, max=21,
                  help="6 to 21. Guests under 6 can never buy packages."),
        ]),
    "restaurants": dict(
        page=20, title="Restaurants", one="restaurant", table="APT_RESTAURANT", pk="RESTAURANT_ID",
        intro="Places to eat and drink onboard, with their hours and the meals they serve.",
        order="x.DECK_NO, x.RESTAURANT_NAME",
        search=["RESTAURANT_NAME", "CUISINE_TYPE"],
        extra={"MEALS": """(SELECT GROUP_CONCAT(m.MEAL_NAME ORDER BY m.MEAL_TYPE_ID SEPARATOR ', ')
                           FROM APT_RESTAURANT_MEAL rm JOIN APT_MEAL_TYPE m ON m.MEAL_TYPE_ID = rm.MEAL_TYPE_ID
                           WHERE rm.RESTAURANT_ID = x.RESTAURANT_ID)"""},
        columns=[("RESTAURANT_NAME", "Restaurant"), ("CUISINE_TYPE", "Cuisine"), ("DECK_NO", "Deck"),
                 ("OPEN_TIME", "Opens"), ("CLOSE_TIME", "Closes"), ("MEALS", "Serves")],
        in_use=[],  # nothing else points at a restaurant except its own meal list
        validate=check_restaurant,
        fields=[
            field("RESTAURANT_NAME", "Restaurant name", maxlen=50),
            field("CUISINE_TYPE", "Cuisine", maxlen=30),
            field("DECK_NO", "Deck", kind="int", min=1, max=25),
            field("OPEN_TIME", "Opens at", kind="time"),
            field("CLOSE_TIME", "Closes at", kind="time", help="Must be later than the opening time."),
            field("MEALS", "Meals served", kind="multi", required=False,
                  options="SELECT MEAL_TYPE_ID, MEAL_NAME FROM APT_MEAL_TYPE ORDER BY MEAL_TYPE_ID",
                  link=("APT_RESTAURANT_MEAL", "RESTAURANT_ID", "MEAL_TYPE_ID")),
        ]),
    "activities": dict(
        page=20, title="Activities", one="activity", table="APT_ACTIVITY", pk="ACTIVITY_ID",
        intro="Onboard activities such as the theater, pools and gym, and the decks they're on.",
        order="x.ACTIVITY_NAME",
        search=["ACTIVITY_NAME"],
        extra={"DECKS": """(SELECT GROUP_CONCAT(u.DECK_NO ORDER BY u.UNIT_NO SEPARATOR ', ')
                           FROM APT_ACTIVITY_UNIT u WHERE u.ACTIVITY_ID = x.ACTIVITY_ID)"""},
        columns=[("ACTIVITY_NAME", "Activity"), ("MIN_AGE", "Min age"), ("DECKS", "Units on decks")],
        in_use=[],
        # An activity's units are part of it, so deleting the activity deletes them too.
        cascade=[("APT_ACTIVITY_UNIT", "ACTIVITY_ID")],
        fields=[
            field("ACTIVITY_NAME", "Activity name", maxlen=40),
            field("MIN_AGE", "Minimum age", kind="int", min=0, max=21, help="0 means no age limit."),
        ]),
}


def entity_or_404(kind):
    e = STAFF_ENTITIES.get(kind)
    if e is None:
        abort(404)
    return e


def field_options(cur, f):
    """A select field's choices as [(value, label)]."""
    if isinstance(f["options"], str):
        cur.execute(f["options"])
        return [tuple(r.values()) for r in cur.fetchall()]
    return f["options"]


def read_form(cur, e, current=None):
    """Check the submitted form against the field list. Returns (values, error)."""
    values = {}
    for f in e["fields"]:
        if f["kind"] == "multi":
            choices = {str(v): v for v, _ in field_options(cur, f)}
            picked = request.form.getlist(f["name"])
            if any(p not in choices for p in picked):
                return None, f"Please choose {f['label'].lower()} from the list."
            if f["required"] and not picked:
                return None, f"{f['label']} is required."
            values[f["name"]] = sorted({choices[p] for p in picked})
            continue
        raw = request.form.get(f["name"], "").strip()
        locked = current is not None and f["name"] in e.get("locked_when_used", []) and current["IN_USE"]
        if locked:
            values[f["name"]] = current[f["name"]]
            continue
        if raw == "":
            if f["required"]:
                return None, f"{f['label']} is required."
            values[f["name"]] = None
            continue
        if f["kind"] == "text":
            if f["maxlen"] and len(raw) > f["maxlen"]:
                return None, f"{f['label']} can be at most {f['maxlen']} characters."
            values[f["name"]] = raw
        elif f["kind"] in ("int", "decimal"):
            try:
                v = int(raw) if f["kind"] == "int" else Decimal(raw)
            except (ValueError, InvalidOperation):
                return None, f"{f['label']} must be a number."
            if (f["min"] is not None and v < Decimal(str(f["min"]))) or \
               (f["max"] is not None and v > Decimal(str(f["max"]))):
                return None, f"{f['label']} must be between {f['min']} and {f['max']}."
            if f["step"] == 0.5 and (v * 2) % 1 != 0:
                return None, f"{f['label']} must be a whole or half number."
            values[f["name"]] = v
        elif f["kind"] == "time":
            m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", raw)
            if not m:
                return None, f"{f['label']} must be a time like 07:30."
            values[f["name"]] = int(m.group(1)) * 100 + int(m.group(2))
        elif f["kind"] == "select":
            choices = {str(v): v for v, _ in field_options(cur, f)}
            if raw not in choices:
                return None, f"Please choose a {f['label'].lower()}."
            values[f["name"]] = choices[raw]
    return values, None


def friendly_db_error(err):
    if err.errno == 1451:
        return "This is still used elsewhere, so it can't be deleted."
    if err.errno == 3819:
        return "One of the values is out of the allowed range."
    if err.errno == 1062:
        return "That already exists."
    return "Could not save. Please check the values and try again."


def multi_fields(e):
    return [f for f in e["fields"] if f["kind"] == "multi"]


def load_entity_row(cur, e, row_id, lock=False):
    extra = ", ".join(f"{sql} AS {name}" for name, sql in e["extra"].items())
    in_use = " + ".join(f"({e['extra'][c]})" for c in e["in_use"]) or "0"
    cur.execute(f"SELECT x.*, {extra}, ({in_use}) AS IN_USE FROM {e['table']} x "
                f"WHERE x.{e['pk']} = %s" + (" FOR UPDATE" if lock else ""), (row_id,))
    row = cur.fetchone()
    if row is not None:
        for f in multi_fields(e):
            table, fk, col = f["link"]
            cur.execute(f"SELECT {col} AS V FROM {table} WHERE {fk} = %s", (row_id,))
            row[f["name"]] = [r["V"] for r in cur.fetchall()]
    return row


def save_links(cur, e, row_id, values):
    """Replace this row's link-table rows (e.g. a restaurant's meals) with the ones ticked."""
    for f in multi_fields(e):
        table, fk, col = f["link"]
        cur.execute(f"DELETE FROM {table} WHERE {fk} = %s", (row_id,))
        for v in values[f["name"]]:
            cur.execute(f"INSERT INTO {table} ({fk}, {col}) VALUES (%s, %s)", (row_id, v))


@app.route("/staff/manage/<kind>")
@role_required("employee")
def staff_list(kind):
    e = entity_or_404(kind)
    q = request.args.get("q", "").strip()
    where, params = [], []
    if q:
        where.append("(" + " OR ".join(f"x.{c} LIKE %s" for c in e["search"]) + ")")
        params += [f"%{q}%"] * len(e["search"])

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    filters, chosen = [], {}
    for col, label, sql in e.get("filters", []):
        cur.execute(sql)
        opts = [tuple(r.values()) for r in cur.fetchall()]
        val = request.args.get(col, type=int)
        if val is not None and val in {v for v, _ in opts}:
            where.append(f"x.{col} = %s")
            params.append(val)
            chosen[col] = val
        filters.append((col, label, opts))

    extra = ", ".join(f"{sql} AS {name}" for name, sql in e["extra"].items())
    rows, total, page, pages = fetch_page(
        cur, f"SELECT x.*, {extra}", f"FROM {e['table']} x", where, params, e["order"])
    cur.close()
    conn.close()
    return render_template("staff_manage_list.html", e=e, kind=kind, rows=rows, total=total,
                           page=page, pages=pages, q=q, filters=filters, chosen=chosen)


@app.route("/staff/manage/<kind>/new", methods=["GET", "POST"])
@app.route("/staff/manage/<kind>/<int:row_id>/edit", methods=["GET", "POST"])
@role_required("employee")
def staff_edit(kind, row_id=None):
    e = entity_or_404(kind)
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    row = None
    if row_id is not None:
        row = load_entity_row(cur, e, row_id)
        if row is None:
            cur.close()
            conn.close()
            abort(404)

    if request.method == "POST":
        values, error = read_form(cur, e, row)
        if error is None and e.get("validate"):
            error = e["validate"](cur, values, row_id)
        if error is None:
            cols = [c for c in values if c not in {f["name"] for f in multi_fields(e)}]
            try:
                conn.rollback()  # close the read-only transaction the SELECTs above opened
                conn.start_transaction()
                if row_id is None:
                    # IDs are not AUTO_INCREMENT in the Part 1 schema: take the next one under a lock
                    cur.execute(f"SELECT COALESCE(MAX({e['pk']}), 0) + 1 AS N FROM {e['table']} FOR UPDATE")
                    new_id = cur.fetchone()["N"]
                    cur.execute(f"INSERT INTO {e['table']} ({e['pk']}, {', '.join(cols)}) "
                                f"VALUES ({', '.join(['%s'] * (len(cols) + 1))})",
                                [new_id] + [values[c] for c in cols])
                    save_links(cur, e, new_id, values)
                    msg = f"{e['one'].capitalize()} added."
                else:
                    cur.execute(f"UPDATE {e['table']} SET {', '.join(c + ' = %s' for c in cols)} "
                                f"WHERE {e['pk']} = %s", [values[c] for c in cols] + [row_id])
                    save_links(cur, e, row_id, values)
                    msg = "Changes saved."
                conn.commit()
                cur.close()
                conn.close()
                flash(msg, "success")
                return redirect(url_for("staff_list", kind=kind))
            except mysql.connector.Error as err:
                conn.rollback()
                error = friendly_db_error(err)
        flash(error, "error")
        # show what they typed again
        locked = e.get("locked_when_used", []) if row and row["IN_USE"] else []
        row = dict(row or {}, **{f["name"]: (request.form.getlist(f["name"]) if f["kind"] == "multi"
                                             else request.form.get(f["name"], ""))
                                 for f in e["fields"] if f["name"] not in locked})

    options = {f["name"]: field_options(cur, f) for f in e["fields"] if f["kind"] in ("select", "multi")}
    cur.close()
    conn.close()
    return render_template("staff_manage_form.html", e=e, kind=kind, row=row, row_id=row_id,
                           options=options)


@app.route("/staff/manage/<kind>/<int:row_id>/delete", methods=["POST"])
@role_required("employee")
def staff_delete(kind, row_id):
    e = entity_or_404(kind)
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    conn.start_transaction()
    row = load_entity_row(cur, e, row_id, lock=True)
    if row is None:
        conn.rollback()
        cur.close()
        conn.close()
        abort(404)
    if row["IN_USE"]:
        conn.rollback()
        flash(f"This {e['one']} can't be deleted because {e['in_use_msg']}.", "error")
    else:
        try:
            children = [(f["link"][0], f["link"][1]) for f in multi_fields(e)] + e.get("cascade", [])
            for table, fk in children:
                cur.execute(f"DELETE FROM {table} WHERE {fk} = %s", (row_id,))
            cur.execute(f"DELETE FROM {e['table']} WHERE {e['pk']} = %s", (row_id,))
            conn.commit()
            flash(f"{e['one'].capitalize()} deleted.", "success")
        except mysql.connector.Error as err:
            conn.rollback()
            flash(friendly_db_error(err), "error")
    cur.close()
    conn.close()
    return redirect(url_for("staff_list", kind=kind))


# ----- Page 14: trips and their itinerary -----------------------------------

def parse_dt(s):
    """'2027-01-09T16:00' (from <input type=datetime-local>) -> datetime, or None."""
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def trip_form_lists(cur):
    cur.execute("SELECT PORT_ID, CONCAT(CITY, ' – ', PORT_NAME) AS LABEL FROM APT_PORT ORDER BY CITY")
    ports = cur.fetchall()
    cur.execute("SELECT SHIP_ID, SHIP_NAME, (SELECT COUNT(*) FROM APT_STATEROOM r WHERE r.SHIP_ID = s.SHIP_ID) AS ROOMS "
                "FROM APT_SHIP s ORDER BY SHIP_NAME")
    ships = cur.fetchall()
    return ports, ships


def load_trip(cur, trip_id, lock=False):
    cur.execute("""
        SELECT t.*, s.SHIP_NAME,
               (SELECT COUNT(*) FROM APT_PASSENGER_GROUP g WHERE g.TRIP_ID = t.TRIP_ID) AS BOOKINGS,
               (SELECT COUNT(*) FROM APT_TRIP_STATEROOM ts WHERE ts.TRIP_ID = t.TRIP_ID) AS ROOMS,
               (t.START_DATETIME <= NOW()) AS STARTED
        FROM APT_TRIP t JOIN APT_SHIP s ON t.SHIP_ID = s.SHIP_ID
        WHERE t.TRIP_ID = %s""" + (" FOR UPDATE" if lock else ""), (trip_id,))
    return cur.fetchone()


def resequence_stops(cur, trip_id):
    """Number the stops 1, 2, 3... in arrival order."""
    cur.execute("SELECT PORT_ID FROM APT_PORT_STOP WHERE TRIP_ID = %s ORDER BY ARRIVAL_DATETIME", (trip_id,))
    for i, r in enumerate(cur.fetchall(), start=1):
        cur.execute("UPDATE APT_PORT_STOP SET STOP_SEQ = %s WHERE TRIP_ID = %s AND PORT_ID = %s",
                    (i, trip_id, r["PORT_ID"]))


@app.route("/staff/trips")
@role_required("employee")
def staff_trips():
    q = request.args.get("q", "").strip()
    when = request.args.get("when", "upcoming")
    ship = request.args.get("ship", type=int)
    where, params = [], []
    if q:
        if q.isdigit():
            where.append("t.TRIP_ID = %s")
            params.append(int(q))
        else:
            where.append("(t.TRIP_NAME LIKE %s OR sp.CITY LIKE %s OR ep.CITY LIKE %s)")
            params += [f"%{q}%"] * 3
    if when == "upcoming":
        where.append("t.START_DATETIME > NOW()")
    elif when == "past":
        where.append("t.START_DATETIME <= NOW()")
    if ship:
        where.append("t.SHIP_ID = %s")
        params.append(ship)

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    rows, total, page, pages = fetch_page(
        cur,
        """SELECT t.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, t.END_DATETIME, s.SHIP_NAME,
                  sp.CITY AS START_CITY, ep.CITY AS END_CITY,
                  (SELECT COUNT(*) FROM APT_PORT_STOP ps WHERE ps.TRIP_ID = t.TRIP_ID) AS STOPS,
                  (SELECT COUNT(*) FROM APT_TRIP_STATEROOM ts WHERE ts.TRIP_ID = t.TRIP_ID) AS ROOMS,
                  (SELECT COUNT(*) FROM APT_TRIP_STATEROOM ts WHERE ts.TRIP_ID = t.TRIP_ID
                      AND ts.GROUP_ID IS NOT NULL) AS BOOKED""",
        """FROM APT_TRIP t
           JOIN APT_SHIP s  ON t.SHIP_ID = s.SHIP_ID
           JOIN APT_PORT sp ON t.START_PORT_ID = sp.PORT_ID
           JOIN APT_PORT ep ON t.END_PORT_ID = ep.PORT_ID""",
        where, params,
        "t.START_DATETIME" + (" DESC" if when == "past" else ""))
    _, ships = trip_form_lists(cur)
    cur.close()
    conn.close()
    return render_template("staff_trips.html", rows=rows, total=total, page=page, pages=pages,
                           q=q, when=when, ship=ship, ships=ships)


@app.route("/staff/trips/new", methods=["GET", "POST"])
@app.route("/staff/trips/<int:trip_id>/edit", methods=["GET", "POST"])
@role_required("employee")
def staff_trip_edit(trip_id=None):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    trip = None
    if trip_id is not None:
        trip = load_trip(cur, trip_id)
        if trip is None:
            cur.close()
            conn.close()
            abort(404)

    ports, ships = trip_form_lists(cur)

    if request.method == "POST":
        f = request.form
        name = f.get("trip_name", "").strip()
        start, end = parse_dt(f.get("start_datetime")), parse_dt(f.get("end_datetime"))
        start_port = f.get("start_port_id", type=int)
        end_port = f.get("end_port_id", type=int)
        port_ids = {p["PORT_ID"] for p in ports}
        error = None

        if trip and trip["STARTED"]:
            error = "This trip has already started and can't be changed."
        elif len(name) > 60:
            error = "Trip name can be at most 60 characters."
        elif not (start and end) or end <= start:
            error = "Please enter a start and an end, with the end after the start."
        elif start_port not in port_ids or end_port not in port_ids:
            error = "Please choose the start and end ports."
        elif trip is None and start <= datetime.now():
            error = "A new trip must start in the future."

        if error is None and trip is None:
            ship_id = f.get("ship_id", type=int)
            try:
                base_price = Decimal(f.get("base_price", "")).quantize(Decimal("0.01"))
            except InvalidOperation:
                base_price = None
            if ship_id not in {s["SHIP_ID"] for s in ships}:
                error = "Please choose a ship."
            elif base_price is None or base_price <= 0:
                error = "Please enter a starting price per night greater than $0."

        if error is None and trip is not None:
            # Existing stops must still fit inside the new dates
            cur.execute("SELECT MIN(ARRIVAL_DATETIME) AS A, MAX(DEPARTURE_DATETIME) AS D "
                        "FROM APT_PORT_STOP WHERE TRIP_ID = %s", (trip_id,))
            s = cur.fetchone()
            if s["A"] and (s["A"] < start or s["D"] > end):
                error = "Some port stops would fall outside these dates. Change or remove them first."

        if error is None:
            try:
                conn.rollback()  # close the read-only transaction the SELECTs above opened
                conn.start_transaction()
                if trip is None:
                    cur.execute("SELECT COALESCE(MAX(TRIP_ID), 0) + 1 AS N FROM APT_TRIP FOR UPDATE")
                    trip_id = cur.fetchone()["N"]
                    cur.execute("""INSERT INTO APT_TRIP (TRIP_ID, TRIP_NAME, START_DATETIME, END_DATETIME,
                                                         START_PORT_ID, END_PORT_ID, SHIP_ID)
                                   VALUES (%s, NULLIF(%s, ''), %s, %s, %s, %s, %s)""",
                                (trip_id, name, start, end, start_port, end_port, ship_id))
                    # Offer every room on the ship, scaled by room size from the starting price
                    cur.execute("""
                        INSERT INTO APT_TRIP_STATEROOM (PRICE_PER_NIGHT, GROUP_ID, TRIP_ID, STATEROOM_ID)
                        SELECT ROUND(%s * GREATEST(1, ty.SIZE_SQFT / (SELECT MIN(SIZE_SQFT) FROM APT_STATEROOM_TYPE)), 2),
                               NULL, %s, r.STATEROOM_ID
                        FROM APT_STATEROOM r JOIN APT_STATEROOM_TYPE ty ON r.TYPE_ID = ty.TYPE_ID
                        WHERE r.SHIP_ID = %s""", (base_price, trip_id, ship_id))
                    msg = f"Trip #{trip_id} created with {cur.rowcount} rooms. Now add its port stops."
                else:
                    cur.execute("""UPDATE APT_TRIP SET TRIP_NAME = NULLIF(%s, ''), START_DATETIME = %s,
                                          END_DATETIME = %s, START_PORT_ID = %s, END_PORT_ID = %s
                                   WHERE TRIP_ID = %s""",
                                (name, start, end, start_port, end_port, trip_id))
                    msg = "Trip saved."
                conn.commit()
                cur.close()
                conn.close()
                flash(msg, "success")
                return redirect(url_for("staff_trip_edit", trip_id=trip_id))
            except mysql.connector.Error as err:
                conn.rollback()
                error = friendly_db_error(err)
        flash(error, "error")

    stops = []
    if trip is not None:
        cur.execute("""SELECT ps.STOP_SEQ, ps.PORT_ID, ps.ARRIVAL_DATETIME, ps.DEPARTURE_DATETIME,
                              p.PORT_NAME, p.CITY, p.COUNTRY
                       FROM APT_PORT_STOP ps JOIN APT_PORT p ON ps.PORT_ID = p.PORT_ID
                       WHERE ps.TRIP_ID = %s ORDER BY ps.STOP_SEQ""", (trip_id,))
        stops = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("staff_trip_form.html", trip=trip, ports=ports, ships=ships,
                           stops=stops, form=request.form if request.method == "POST" else {})


@app.route("/staff/trips/<int:trip_id>/stops", methods=["POST"])
@role_required("employee")
def staff_trip_add_stop(trip_id):
    port_id = request.form.get("port_id", type=int)
    arrive, depart = parse_dt(request.form.get("arrival")), parse_dt(request.form.get("departure"))
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    conn.start_transaction()
    trip = load_trip(cur, trip_id, lock=True)
    if trip is None:
        conn.rollback()
        cur.close()
        conn.close()
        abort(404)

    cur.execute("SELECT 1 FROM APT_PORT WHERE PORT_ID = %s", (port_id,))
    if trip["STARTED"]:
        error = "This trip has already started and can't be changed."
    elif not cur.fetchone():
        error = "Please choose a port."
    elif not (arrive and depart) or depart <= arrive:
        error = "Please enter an arrival and a departure, with departure after arrival."
    elif arrive <= trip["START_DATETIME"] or depart >= trip["END_DATETIME"]:
        error = "The stop must be between the trip's start and end."
    else:
        cur.execute("""SELECT 1 FROM APT_PORT_STOP WHERE TRIP_ID = %s
                         AND ARRIVAL_DATETIME < %s AND DEPARTURE_DATETIME > %s""", (trip_id, depart, arrive))
        error = "This stop overlaps another stop." if cur.fetchone() else None

    if error is None:
        try:
            cur.execute("""INSERT INTO APT_PORT_STOP (STOP_SEQ, ARRIVAL_DATETIME, DEPARTURE_DATETIME, TRIP_ID, PORT_ID)
                           VALUES (30, %s, %s, %s, %s)""", (arrive, depart, trip_id, port_id))
            resequence_stops(cur, trip_id)
            conn.commit()
            flash("Port stop added.", "success")
        except mysql.connector.Error as err:
            conn.rollback()
            flash("This trip already stops at that port." if err.errno == 1062 else friendly_db_error(err), "error")
    else:
        conn.rollback()
        flash(error, "error")
    cur.close()
    conn.close()
    return redirect(url_for("staff_trip_edit", trip_id=trip_id) + "#stops")


@app.route("/staff/trips/<int:trip_id>/stops/<int:port_id>/delete", methods=["POST"])
@role_required("employee")
def staff_trip_delete_stop(trip_id, port_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    conn.start_transaction()
    trip = load_trip(cur, trip_id, lock=True)
    if trip is None:
        conn.rollback()
        cur.close()
        conn.close()
        abort(404)
    if trip["STARTED"]:
        conn.rollback()
        flash("This trip has already started and can't be changed.", "error")
    else:
        cur.execute("DELETE FROM APT_PORT_STOP WHERE TRIP_ID = %s AND PORT_ID = %s", (trip_id, port_id))
        resequence_stops(cur, trip_id)
        conn.commit()
        flash("Port stop removed.", "success")
    cur.close()
    conn.close()
    return redirect(url_for("staff_trip_edit", trip_id=trip_id) + "#stops")


@app.route("/staff/trips/<int:trip_id>/delete", methods=["POST"])
@role_required("employee")
def staff_trip_delete(trip_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    conn.start_transaction()
    trip = load_trip(cur, trip_id, lock=True)
    if trip is None:
        conn.rollback()
        cur.close()
        conn.close()
        abort(404)
    if trip["BOOKINGS"]:
        conn.rollback()
        flash("This trip has bookings, so it can't be deleted.", "error")
        target = url_for("staff_trip_edit", trip_id=trip_id)
    else:
        cur.execute("DELETE FROM APT_PORT_STOP WHERE TRIP_ID = %s", (trip_id,))
        cur.execute("DELETE FROM APT_TRIP_STATEROOM WHERE TRIP_ID = %s", (trip_id,))
        cur.execute("DELETE FROM APT_TRIP WHERE TRIP_ID = %s", (trip_id,))
        conn.commit()
        flash(f"Trip #{trip_id} deleted.", "success")
        target = url_for("staff_trips")
    cur.close()
    conn.close()
    return redirect(target)


# ----- Page 18: room prices per trip ----------------------------------------

@app.route("/staff/prices", methods=["GET", "POST"])
@role_required("employee")
def staff_prices():
    trip_id = request.values.get("trip_id", type=int)
    type_id = request.values.get("type_id", type=int)

    if request.method == "POST" and trip_id:
        conn = get_db()
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT START_DATETIME <= NOW() AS STARTED FROM APT_TRIP WHERE TRIP_ID = %s", (trip_id,))
        t = cur.fetchone()
        if t is None:
            cur.close()
            conn.close()
            abort(404)

        # Which free rooms to change: one room, or every free room (of one type) for a % change
        stateroom_id = request.form.get("stateroom_id", type=int)
        sql = """SELECT ts.STATEROOM_ID, ts.PRICE_PER_NIGHT FROM APT_TRIP_STATEROOM ts
                 JOIN APT_STATEROOM r ON ts.STATEROOM_ID = r.STATEROOM_ID
                 WHERE ts.TRIP_ID = %s AND ts.GROUP_ID IS NULL"""
        params = [trip_id]
        if stateroom_id:
            sql += " AND ts.STATEROOM_ID = %s"
            params.append(stateroom_id)
        elif type_id:
            sql += " AND r.TYPE_ID = %s"
            params.append(type_id)
        cur.execute(sql, params)
        targets = cur.fetchall()
        cur.close()
        conn.close()

        error, changes = None, []
        try:
            if stateroom_id:
                new = Decimal(request.form.get("price", "")).quantize(Decimal("0.01"))
                changes = [(r["STATEROOM_ID"], new) for r in targets]
            else:
                pct = Decimal(request.form.get("percent", ""))
                if pct == 0 or not (-90 <= pct <= 500):
                    error = "Enter a change between -90% and +500% (not 0)."
                changes = [(r["STATEROOM_ID"], (r["PRICE_PER_NIGHT"] * (1 + pct / 100)).quantize(Decimal("0.01")))
                           for r in targets]
        except InvalidOperation:
            error = "Please enter a number."

        if t["STARTED"]:
            error = "This trip has already started; its prices can't change."
        elif error is None and not changes:
            error = "That room is booked, so its price can't change." if stateroom_id else "No free rooms to change."
        elif error is None and any(p <= 0 or p > Decimal("999999.99") for _, p in changes):
            error = "Prices must be more than $0."

        if error:
            flash(error, "error")
        else:
            failed = 0
            for sid, price in changes:
                # Tirth's procedure; the history trigger logs every change with our username
                _, err = run_proc("APT_SET_ROOM_PRICE", (trip_id, sid, price))
                if err:
                    failed += 1
                    error = err
            if failed:
                flash(f"{len(changes) - failed} price(s) changed, {failed} failed: {error}", "error")
            else:
                flash(f"Price updated." if stateroom_id else f"{len(changes)} free room prices updated.", "success")
        return redirect(url_for("staff_prices", trip_id=trip_id, type_id=type_id or None))

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""SELECT t.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, s.SHIP_NAME
                   FROM APT_TRIP t JOIN APT_SHIP s ON t.SHIP_ID = s.SHIP_ID
                   WHERE t.START_DATETIME > NOW() ORDER BY t.START_DATETIME""")
    trips = cur.fetchall()
    cur.execute("SELECT TYPE_ID, TYPE_NAME FROM APT_STATEROOM_TYPE ORDER BY TYPE_NAME")
    types = cur.fetchall()

    trip, rooms, summary = None, [], []
    if trip_id:
        trip = load_trip(cur, trip_id)
        if trip is None:
            cur.close()
            conn.close()
            abort(404)
        cur.execute("""
            SELECT ts.STATEROOM_ID, ts.PRICE_PER_NIGHT, ts.GROUP_ID, r.ROOM_NO, r.DECK_NO,
                   r.ROOM_LOCATION, ty.TYPE_ID, ty.TYPE_NAME, ty.NUM_BEDS
            FROM APT_TRIP_STATEROOM ts
            JOIN APT_STATEROOM r       ON ts.STATEROOM_ID = r.STATEROOM_ID
            JOIN APT_STATEROOM_TYPE ty ON r.TYPE_ID = ty.TYPE_ID
            WHERE ts.TRIP_ID = %s""" + (" AND ty.TYPE_ID = %s" if type_id else "") + """
            ORDER BY ty.SIZE_SQFT DESC, r.DECK_NO, r.ROOM_NO""",
            (trip_id, type_id) if type_id else (trip_id,))
        rooms = cur.fetchall()
        cur.execute("""
            SELECT ty.TYPE_NAME, COUNT(*) AS ROOMS, SUM(ts.GROUP_ID IS NULL) AS FREE,
                   MIN(ts.PRICE_PER_NIGHT) AS LO, MAX(ts.PRICE_PER_NIGHT) AS HI
            FROM APT_TRIP_STATEROOM ts
            JOIN APT_STATEROOM r       ON ts.STATEROOM_ID = r.STATEROOM_ID
            JOIN APT_STATEROOM_TYPE ty ON r.TYPE_ID = ty.TYPE_ID
            WHERE ts.TRIP_ID = %s GROUP BY ty.TYPE_ID, ty.TYPE_NAME, ty.SIZE_SQFT
            ORDER BY ty.SIZE_SQFT DESC""", (trip_id,))
        summary = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("staff_prices.html", trips=trips, types=types, trip=trip,
                           rooms=rooms, summary=summary, trip_id=trip_id, type_id=type_id)


# ---------------------------------------------------------------------------
# Staff pages 21-24 (Aditya): read-only lists of bookings, payments and the
# two history tables. Every filter value is either whitelisted or passed to
# MySQL as a %s parameter, so nothing the user types becomes SQL.
# ---------------------------------------------------------------------------
PAGE_SIZE = 50


@app.template_filter("money")
def money(value):
    """1234.5 -> $1,234.50 ; -20 -> -$20.00"""
    value = Decimal(value or 0)
    return ("-" if value < 0 else "") + "${:,.2f}".format(abs(value))


@app.template_filter("hhmm")
def hhmm(value):
    """Part 1 stores times as HHMM integers: 700 -> 07:00. Text the user typed is shown as is."""
    if isinstance(value, int):
        return f"{value // 100:02d}:{value % 100:02d}"
    return value or ""


def page_number():
    try:
        return max(1, int(request.args.get("page", 1)))
    except ValueError:
        return 1


def fetch_page(cur, select_sql, from_sql, where, params, order_sql):
    """Run one filtered, paged list query. Returns (rows, total, page, pages)."""
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    cur.execute(f"SELECT COUNT(*) AS N {from_sql}{where_sql}", params)
    total = cur.fetchone()["N"]
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(page_number(), pages)
    cur.execute(f"{select_sql} {from_sql}{where_sql} ORDER BY {order_sql} LIMIT %s OFFSET %s",
                params + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    return cur.fetchall(), total, page, pages


def date_arg(name):
    """Read a YYYY-MM-DD query value, or None if it's missing or invalid."""
    try:
        return date.fromisoformat(request.args.get(name, ""))
    except ValueError:
        return None


@app.route("/staff/bookings")
@role_required("employee", "owner")
def staff_bookings():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    paid = request.args.get("paid", "")
    when = request.args.get("when", "")

    where, params = [], []
    if q:
        if q.isdigit():
            where.append("(b.GROUP_ID = %s OR b.TRIP_ID = %s)")
            params += [int(q), int(q)]
        else:
            where.append("(b.CUSTOMER_NAME LIKE %s OR b.TRIP_NAME LIKE %s OR b.SHIP_NAME LIKE %s)")
            params += [f"%{q}%"] * 3
    if status in ("ACTIVE", "CANCELLED"):
        where.append("b.BOOKING_STATUS = %s")
        params.append(status)
    if paid == "full":
        where.append("b.BOOKING_STATUS = 'ACTIVE' AND b.TOTAL_COST > 0 AND b.BALANCE_DUE <= 0")
    elif paid == "part":
        where.append("b.BOOKING_STATUS = 'ACTIVE' AND b.TOTAL_PAID > 0 AND b.BALANCE_DUE > 0")
    elif paid == "none":
        where.append("b.BOOKING_STATUS = 'ACTIVE' AND b.TOTAL_PAID = 0 AND b.TOTAL_COST > 0")
    if when == "upcoming":
        where.append("b.START_DATETIME > NOW()")
    elif when == "sailing":
        where.append("b.START_DATETIME <= NOW() AND b.END_DATETIME > NOW()")
    elif when == "past":
        where.append("b.END_DATETIME <= NOW()")

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    rows, total, page, pages = fetch_page(
        cur,
        """SELECT b.GROUP_ID, b.GROUP_TYPE, b.BOOKING_STATUS, b.CUSTOMER_ID, b.CUSTOMER_NAME,
                  b.TRIP_ID, b.TRIP_NAME, b.SHIP_NAME, b.START_DATETIME, b.END_DATETIME,
                  b.PASSENGERS, b.ROOMS_BOOKED, b.ROOM_NUMBERS,
                  b.TOTAL_COST, b.TOTAL_PAID, b.TOTAL_REFUNDED, b.BALANCE_DUE""",
        "FROM APT_BOOKING_SUMMARY_V b", where, params,
        "b.START_DATETIME DESC, b.GROUP_ID DESC")
    cur.close()
    conn.close()
    return render_template("staff_bookings.html", rows=rows, total=total, page=page, pages=pages,
                           q=q, status=status, paid=paid, when=when)


@app.route("/staff/payments")
@role_required("employee", "owner")
def staff_payments():
    q = request.args.get("q", "").strip()
    method = request.args.get("method", "")
    status = request.args.get("status", "")
    date_from, date_to = date_arg("from"), date_arg("to")

    where, params = [], []
    if q:
        if q.isdigit():
            where.append("(p.PAYMENT_ID = %s OR p.GROUP_ID = %s)")
            params += [int(q), int(q)]
        else:
            where.append("(CONCAT(c.FIRST_NAME, ' ', c.LAST_NAME) LIKE %s OR t.TRIP_NAME LIKE %s)")
            params += [f"%{q}%"] * 2
    if method in ("Credit Card", "Debit Card", "PayPal", "Bank Transfer"):
        where.append("p.PAYMENT_METHOD = %s")
        params.append(method)
    if status in ("PAID", "REFUNDED"):
        where.append("p.PAYMENT_STATUS = %s")
        params.append(status)
    if date_from:
        where.append("p.PAYMENT_DATE >= %s")
        params.append(date_from)
    if date_to:
        where.append("p.PAYMENT_DATE <= %s")
        params.append(date_to)

    from_sql = """FROM APT_PAYMENT p
                  JOIN APT_PASSENGER_GROUP g ON g.GROUP_ID = p.GROUP_ID
                  JOIN APT_TRIP t            ON t.TRIP_ID  = g.TRIP_ID
                  LEFT JOIN APT_CUSTOMER c   ON c.CUSTOMER_ID = g.CUSTOMER_ID"""
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    rows, total, page, pages = fetch_page(
        cur,
        """SELECT p.PAYMENT_ID, p.PAYMENT_DATE, p.AMOUNT_USD, p.PAYMENT_METHOD, p.PAYMENT_STATUS,
                  p.GROUP_ID, t.TRIP_ID, t.TRIP_NAME,
                  CONCAT(c.FIRST_NAME, ' ', c.LAST_NAME) AS CUSTOMER_NAME""",
        from_sql, where, params, "p.PAYMENT_DATE DESC, p.PAYMENT_ID DESC")

    # totals for everything that matches the filters (not just this page)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    cur.execute(f"""SELECT COALESCE(SUM(CASE WHEN p.PAYMENT_STATUS = 'PAID' THEN p.AMOUNT_USD END), 0) AS PAID,
                           COALESCE(SUM(CASE WHEN p.PAYMENT_STATUS = 'REFUNDED' THEN p.AMOUNT_USD END), 0) AS REFUNDED
                    {from_sql}{where_sql}""", params)
    sums = cur.fetchone()
    cur.close()
    conn.close()
    return render_template("staff_payments.html", rows=rows, total=total, page=page, pages=pages,
                           sums=sums, q=q, method=method, status=status,
                           date_from=date_from, date_to=date_to)


@app.route("/staff/history/prices")
@role_required("employee", "owner")
def price_history():
    q = request.args.get("q", "").strip()
    by = request.args.get("by", "").strip()
    direction = request.args.get("dir", "")

    where, params = [], []
    if q:
        if q.isdigit():
            where.append("h.TRIP_ID = %s")
            params.append(int(q))
        else:
            where.append("(t.TRIP_NAME LIKE %s OR st.ROOM_NO LIKE %s OR ty.TYPE_NAME LIKE %s)")
            params += [f"%{q}%"] * 3
    if by:
        where.append("h.CHANGED_BY = %s")
        params.append(by)
    if direction == "up":
        where.append("h.NEW_PRICE > h.OLD_PRICE")
    elif direction == "down":
        where.append("h.NEW_PRICE < h.OLD_PRICE")

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    rows, total, page, pages = fetch_page(
        cur,
        """SELECT h.HIST_ID, h.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, s.SHIP_NAME,
                  st.ROOM_NO, ty.TYPE_NAME, h.OLD_PRICE, h.NEW_PRICE,
                  ROUND(100 * (h.NEW_PRICE - h.OLD_PRICE) / h.OLD_PRICE, 1) AS PCT,
                  h.CHANGED_BY, h.CHANGED_AT""",
        """FROM APT_TRIP_STATEROOM_HIST h
           LEFT JOIN APT_TRIP t            ON t.TRIP_ID       = h.TRIP_ID
           LEFT JOIN APT_SHIP s            ON s.SHIP_ID       = t.SHIP_ID
           LEFT JOIN APT_STATEROOM st      ON st.STATEROOM_ID = h.STATEROOM_ID
           LEFT JOIN APT_STATEROOM_TYPE ty ON ty.TYPE_ID      = st.TYPE_ID""",
        where, params, "h.CHANGED_AT DESC, h.HIST_ID DESC")
    cur.execute("SELECT DISTINCT CHANGED_BY FROM APT_TRIP_STATEROOM_HIST ORDER BY CHANGED_BY")
    people = [r["CHANGED_BY"] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return render_template("price_history.html", rows=rows, total=total, page=page, pages=pages,
                           people=people, q=q, by=by, direction=direction)


@app.route("/staff/history/payments")
@role_required("employee", "owner")
def payment_history():
    q = request.args.get("q", "").strip()
    by = request.args.get("by", "").strip()
    kind = request.args.get("kind", "")

    where, params = [], []
    if q.isdigit():
        where.append("(h.PAYMENT_ID = %s OR h.GROUP_ID = %s)")
        params += [int(q), int(q)]
    if by:
        where.append("h.CHANGED_BY = %s")
        params.append(by)
    if kind == "refund":
        where.append("h.OLD_STATUS = 'PAID' AND h.NEW_STATUS = 'REFUNDED'")
    elif kind == "edit":
        where.append("h.CHANGE_TYPE = 'UPDATE' AND h.OLD_STATUS = h.NEW_STATUS")
    elif kind == "delete":
        where.append("h.CHANGE_TYPE = 'DELETE'")

    conn = get_db()
    cur = conn.cursor(dictionary=True)
    rows, total, page, pages = fetch_page(
        cur,
        """SELECT h.HIST_ID, h.PAYMENT_ID, h.GROUP_ID, h.CHANGE_TYPE,
                  h.OLD_AMOUNT, h.NEW_AMOUNT, h.OLD_METHOD, h.NEW_METHOD,
                  h.OLD_STATUS, h.NEW_STATUS, h.OLD_PAY_DATE, h.NEW_PAY_DATE,
                  h.CHANGED_BY, h.CHANGED_AT""",
        "FROM APT_PAYMENT_HIST h", where, params, "h.CHANGED_AT DESC, h.HIST_ID DESC")
    cur.execute("SELECT DISTINCT CHANGED_BY FROM APT_PAYMENT_HIST ORDER BY CHANGED_BY")
    people = [r["CHANGED_BY"] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return render_template("payment_history.html", rows=rows, total=total, page=page, pages=pages,
                           people=people, q=q, by=by, kind=kind)

@app.route("/bookings/<int:group_id>/cancel", methods=["POST"])
@role_required("customer")
def cancel_booking(group_id):
    # Make sure this booking belongs to the logged-in customer
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM APT_PASSENGER_GROUP WHERE GROUP_ID = %s AND CUSTOMER_ID = %s",
                (group_id, session["customer_id"]))
    mine = cur.fetchone()
    cur.close()
    conn.close()
    if not mine:
        abort(404)

    result, error = run_proc("APT_CANCEL_BOOKING", (group_id,))
    if error:
        flash(error, "error")
        return redirect(url_for("booking_detail", group_id=group_id))

    flash(f"Booking #{group_id} was cancelled. Any payments will be refunded.", "success")
    return redirect(url_for("my_dashboard"))

@app.route("/owner/dashboard")
@role_required("owner")
def owner_dashboard():
    conn = get_db()
    cur = conn.cursor(dictionary=True)

    # 1. Which years have data (for the year filter)
    cur.execute("SELECT DISTINCT LEFT(REPORT_MONTH, 4) AS YR FROM APT_OWNER_KPI_V ORDER BY YR")
    years = [r["YR"] for r in cur.fetchall()]

    # 2. The chosen year: from the URL (?year=2027), but only if it's a real year in the list
    year = request.args.get("year")
    if year not in years:
        this_year = str(date.today().year)
        year = this_year if this_year in years else years[-1]

    # 3. One row per month for that year, from Aditya's view
    cur.execute("""
        SELECT REPORT_MONTH, TRIPS, PASSENGERS, ROOM_REVENUE, PACKAGE_REVENUE,
               TOTAL_REVENUE, PAYMENTS_RECEIVED, OCCUPANCY_PCT
        FROM APT_OWNER_KPI_V
        WHERE REPORT_MONTH LIKE %s
        ORDER BY REPORT_MONTH
    """, (year + "-%",))
    months = cur.fetchall()
    cur.close()
    conn.close()

    # 4. Totals for the 4 tiles
    totals = {
        "revenue": sum(m["TOTAL_REVENUE"] for m in months),
        "passengers": sum(m["PASSENGERS"] for m in months),
        "trips": sum(m["TRIPS"] for m in months),
        "occupancy": round(sum(m["OCCUPANCY_PCT"] or 0 for m in months) / len(months), 1) if months else 0,
    }

    # 5. Numbers for the charts (Chart.js needs plain numbers, not Decimal)
    chart = {
        "labels": [m["REPORT_MONTH"] for m in months],
        "rooms": [float(m["ROOM_REVENUE"]) for m in months],
        "packages": [float(m["PACKAGE_REVENUE"]) for m in months],
        "occupancy": [float(m["OCCUPANCY_PCT"] or 0) for m in months],
    }

    return render_template("owner_dashboard.html", year=year, years=years,
                           months=months, totals=totals, chart=chart)

@app.route("/staff/dashboard")
@role_required("employee", "owner")
def staff_dashboard():
    conn = get_db()
    cur = conn.cursor(dictionary=True)

    # 1. Numbers for the 4 tiles (one query, 4 small subqueries)
    cur.execute("""
        SELECT
          (SELECT COUNT(*) FROM APT_TRIP
            WHERE START_DATETIME BETWEEN NOW() AND NOW() + INTERVAL 30 DAY)        AS SAILINGS_30,
          (SELECT COUNT(*) FROM APT_BOOKING_SUMMARY_V
            WHERE BOOKING_STATUS = 'ACTIVE' AND BALANCE_DUE > 0
              AND START_DATETIME > NOW())                                          AS BALANCE_DUE_COUNT,
          (SELECT COALESCE(SUM(AMOUNT_USD), 0) FROM APT_PAYMENT
            WHERE PAYMENT_STATUS = 'PAID'
              AND PAYMENT_DATE >= DATE_FORMAT(CURDATE(), '%Y-%m-01'))              AS PAID_THIS_MONTH,
          (SELECT COALESCE(SUM(AMOUNT_USD), 0) FROM APT_PAYMENT
            WHERE PAYMENT_STATUS = 'REFUNDED'
              AND PAYMENT_DATE >= DATE_FORMAT(CURDATE(), '%Y-%m-01'))              AS REFUNDED_THIS_MONTH
    """)
    tiles = cur.fetchone()

    # 2. Chart 1: top 10 trips by revenue this year
    cur.execute("""
        SELECT TRIP_ID, TRIP_NAME, START_DATETIME, TOTAL_REVENUE
        FROM APT_TRIP_REVENUE_V
        WHERE YEAR(START_DATETIME) = YEAR(CURDATE())
        ORDER BY TOTAL_REVENUE DESC
        LIMIT 10
    """)
    top_trips = cur.fetchall()

    # 3. Chart 2: most popular packages (how many passengers bought each)
    cur.execute("""
        SELECT p.PACKAGE_NAME, COUNT(*) AS SOLD
        FROM APT_PASSENGER_PACKAGE pp
        JOIN APT_PACKAGE p ON pp.PACKAGE_ID = p.PACKAGE_ID
        GROUP BY p.PACKAGE_NAME
        ORDER BY SOLD DESC
        LIMIT 8
    """)
    packages = cur.fetchall()

    # 4. Table: sailings in the next 30 days, with occupancy
    cur.execute("""
        SELECT TRIP_ID, TRIP_NAME, SHIP_NAME, START_DATETIME,
               TOTAL_BOOKINGS, TOTAL_PASSENGERS, ROOMS_BOOKED, ROOMS_OFFERED, OCCUPANCY_PCT
        FROM APT_TRIP_REVENUE_V
        WHERE START_DATETIME BETWEEN NOW() AND NOW() + INTERVAL 30 DAY
        ORDER BY START_DATETIME
    """)
    upcoming = cur.fetchall()
    cur.close()
    conn.close()

    # 5. Plain numbers for Chart.js
    chart = {
        "trip_labels": [(t["TRIP_NAME"] or "Trip #%d" % t["TRIP_ID"]) + t["START_DATETIME"].strftime(" (%b %d)")
                        for t in top_trips],
        "trip_revenue": [float(t["TOTAL_REVENUE"]) for t in top_trips],
        "package_labels": ["%s (%s)" % (p["PACKAGE_NAME"], "{:,}".format(p["SOLD"])) for p in packages],
        "package_sold": [p["SOLD"] for p in packages],
    }

    return render_template("staff_dashboard.html", tiles=tiles, upcoming=upcoming, chart=chart)

if __name__ == "__main__":
    app.run(debug=True, port=5001)
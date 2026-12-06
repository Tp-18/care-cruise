from functools import wraps
import os
import bcrypt
from flask import Flask, render_template, abort, request, session, redirect, url_for, flash
from db import get_db
import re
import random
import mysql.connector
from datetime import date
from decimal import Decimal, InvalidOperation


app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")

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
            if err.sqlstate == "45000":
                return None, err.msg  # a friendly message from Aditya's procedure
            return None, "Something went wrong. Please try again."
        finally:
            cur.close()
            conn.close()

@app.route("/")
def home():
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    cur.execute("""
        SELECT t.TRIP_ID, t.TRIP_NAME, t.START_DATETIME, t.END_DATETIME,
               s.SHIP_NAME, sp.CITY AS START_CITY
        FROM APT_TRIP t
        JOIN APT_SHIP s  ON t.SHIP_ID = s.SHIP_ID
        JOIN APT_PORT sp ON t.START_PORT_ID = sp.PORT_ID
        WHERE t.START_DATETIME > NOW()
        ORDER BY t.START_DATETIME
        LIMIT 3
    """)
    upcoming = cur.fetchall()
    cur.close()
    conn.close()
    return render_template("home.html", upcoming=upcoming)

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
               ep.PORT_NAME AS END_PORT,   ep.CITY AS END_CITY
        FROM APT_TRIP t
        JOIN APT_SHIP s  ON t.SHIP_ID = s.SHIP_ID
        JOIN APT_PORT sp ON t.START_PORT_ID = sp.PORT_ID
        JOIN APT_PORT ep ON t.END_PORT_ID   = ep.PORT_ID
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
               ep.PORT_NAME AS END_PORT,   ep.CITY AS END_CITY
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


# Temporary page to test that customers get blocked. Delete later.
@app.route("/staff-test")
@role_required("employee", "owner")
def staff_test():
    return "Staff area: only employees and the owner can see this."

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
    cur.execute("SELECT TRIP_ID, TRIP_NAME, START_DATETIME FROM APT_TRIP WHERE TRIP_ID = %s",
                (trip_id,))
    trip = cur.fetchone()
    cur.close()
    conn.close()
    if trip is None:
        abort(404)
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


if __name__ == "__main__":
    app.run(debug=True, port=5001)
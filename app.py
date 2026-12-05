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
        SELECT GROUP_ID, TRIP_ID, TRIP_NAME, START_DATETIME, END_DATETIME,
               SHIP_NAME, PASSENGERS, ROOM_NUMBERS, TOTAL_COST, BALANCE_DUE
        FROM APT_BOOKING_SUMMARY_V
        WHERE CUSTOMER_ID = %s
          AND BOOKING_STATUS = 'ACTIVE'
          AND START_DATETIME > NOW()
        ORDER BY START_DATETIME
    """, (session["customer_id"],))
    bookings = cur.fetchall()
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

    return render_template("booking_detail.html", booking=booking, passengers=passengers,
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

if __name__ == "__main__":
    app.run(debug=True, port=5001)
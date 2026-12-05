from functools import wraps
import os
import bcrypt
from flask import Flask, render_template, abort, request, session, redirect, url_for, flash
from db import get_db
import re
import random
import mysql.connector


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
if __name__ == "__main__":
    app.run(debug=True, port=5001)
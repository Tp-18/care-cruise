import os
from flask import Flask, render_template, abort
from db import get_db

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")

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
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    return render_template("register.html")

if __name__ == "__main__":
    app.run(debug=True, port=5001)
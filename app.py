import os
from flask import Flask, render_template
from db import get_db

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")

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

if __name__ == "__main__":
    app.run(debug=True, port=5001)
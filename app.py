import os
from flask import Flask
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

if __name__ == "__main__":
    app.run(debug=True, port=5001)
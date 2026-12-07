import os
import mysql.connector
from dotenv import load_dotenv

load_dotenv()  # reads the .env file

def get_db():
    conn = mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME"),
    )
    # Module 5: wait at most 10 seconds for a locked row, then give up (error 1205)
    cur = conn.cursor()
    cur.execute("SET SESSION innodb_lock_wait_timeout = 10")
    cur.close()
    return conn
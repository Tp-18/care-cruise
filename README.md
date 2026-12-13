# CARE Cruise Line – Web Application

CS-GY 6083 Principles of Database Systems, Section B, Fall 2026 – Project Part II
**Team APT:** Aditya Patil, Prachi Pradhan, Tirth Patel

A Flask + MySQL web application for CARE Cruise Line, built on our Project Part 1 database.
Customers can browse trips, book rooms, add passengers and packages, pay and cancel.
Employees manage trips, ports, ships, rooms, prices, packages, restaurants and activities.
The owner sees a revenue and occupancy dashboard.

## Tech stack

| Layer | Used |
|---|---|
| Database | MySQL 8+ (InnoDB) |
| Backend | Python 3, Flask, mysql-connector-python |
| Frontend | Jinja2 templates, Bootstrap 5, Chart.js |
| Security | bcrypt, Flask-WTF (CSRF), python-dotenv |

## Project structure

```
care-cruise/
├── app.py              Flask routes (public, customer, employee, owner pages)
├── db.py               MySQL connection (reads .env)
├── requirements.txt    Python packages
├── templates/          HTML pages (Jinja2)
├── static/             CSS, logos, images
├── tools/              script that generated the bulk demo data
└── sql/
    ├── 01_schema.sql         Part 1 tables, keys and CHECK constraints
    ├── 02_sample_data.sql    Part 1 sample data
    ├── 03_users.sql          login tables (customer, employee, user) and Part 2 changes
    ├── 04_history.sql        history tables and triggers
    ├── 05_procedures.sql     stored procedures (booking, payment, cancel, ...)
    ├── 06_views.sql          reporting views
    ├── 07_reports.sql        the 6 report queries
    ├── 08_bulk_data.sql      large demo data set
    ├── 09_demo_stories.sql   hand-made demo examples
    ├── 10_indexes.sql        indexes
    ├── build_db.sh           builds the database (Mac/Linux)
    ├── build_db.ps1          builds the database (Windows)
    └── tests/                database tests and index before/after demo
```

## Setup

### 1. Build the database

Make sure MySQL is running, then from the `care-cruise` folder:

```bash
# Mac / Linux
bash sql/build_db.sh

# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File sql\build_db.ps1
```

This **deletes and rebuilds** the `atp_care` database from all SQL files, in order.
`build_db.sh` uses `/usr/local/mysql/bin/mysql`; change that path if your MySQL is installed somewhere else.

> `sql/run_all.sql` uses `SOURCE`, which does not work on newer MySQL versions. Use `build_db.sh` / `build_db.ps1` instead.

### 2. Install Python packages

```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Create a `.env` file

In the `care-cruise` folder (this file is not uploaded to GitHub):

```
DB_HOST=127.0.0.1
DB_USER=root
DB_PASSWORD=your_mysql_password
DB_NAME=atp_care
SECRET_KEY=any_long_random_text
```

### 4. Run the app

```bash
python app.py
```

Open http://127.0.0.1:5001

## Demo logins

Password for every account: `Care@2026`

| Role | Username |
|---|---|
| Owner | `owner` |
| Employee | `admin` |
| Customer | `priya.shah`, `james.johnson59` |

More demo accounts and example records are listed in `sql/DEMO_GUIDE.md`.

## Main features

- Three roles (customer, employee, owner), each with its own pages
- Booking flow: book a trip, add passengers, book rooms, buy packages, pay, cancel
- Business rules in stored procedures: bookings close 3 days before sailing, a bed for every passenger aged 5+ before payment, age limits on packages
- Row locking (`SELECT ... FOR UPDATE`) so a room cannot be booked twice, with a 10-second lock timeout
- History tables filled by triggers for room price and payment changes
- Owner and staff dashboards with charts
- Indexes on trip start date and payment date

## Security

- Passwords hashed with bcrypt
- Prepared statements and stored procedures against SQL injection
- Jinja2 auto-escaping against XSS
- CSRF tokens on every form
- Role checks on every protected page
- Database password and secret key kept in `.env`, outside the code

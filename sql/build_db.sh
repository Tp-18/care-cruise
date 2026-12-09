#!/bin/bash
# Rebuilds the whole CARE database (DELETES all data in atp_care).
# Run from the care-cruise folder:   bash sql/build_db.sh
cd "$(dirname "$0")"
for f in 01_schema.sql 02_sample_data.sql 03_users.sql 04_history.sql \
         05_procedures.sql 06_views.sql 08_bulk_data.sql 09_demo_stories.sql \
         10_indexes.sql; do
  cat "$f"; echo
done | /usr/local/mysql/bin/mysql -h 127.0.0.1 -u root -p
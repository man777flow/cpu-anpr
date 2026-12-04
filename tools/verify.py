# -*- coding: utf-8 -*-
"""Post-deploy check: what landed in the DB, and whether the web UI answers."""
import json
import sqlite3
import sys
import urllib.request

DB = r"C:\\anpr\\data\\anpr.sqlite"
con = sqlite3.connect(DB)
cols = [r[1] for r in con.execute("PRAGMA table_info(plates)")]
print("columns:", cols)

rows = con.execute(
    "SELECT ts, plate, IFNULL(kind,'-') kind, ROUND(confidence,2), IFNULL(frames,1), IFNULL(raw,'-')"
    " FROM plates ORDER BY id DESC LIMIT 15").fetchall()
print("\nlatest rows (passages):")
for r in rows:
    print("  %s  %-10s %-9s conf=%-5s frames=%-3s raw=%s" % r)

new = con.execute("SELECT COUNT(*), AVG(IFNULL(frames,1)) FROM plates WHERE frames IS NOT NULL").fetchone()
print("\nrows in the new format: %d, average frames per passage: %.1f" % (new[0], new[1] or 0))
con.close()

try:
    with urllib.request.urlopen("http://127.0.0.1:8080/api/search?q=", timeout=10) as r:
        data = json.loads(r.read().decode("utf-8"))
    print("web /api/search: HTTP %s, rows in the response %d" % (r.status, len(data)))
    if data:
        print("  first:", data[0])
except Exception as e:
    print("web did not answer:", e)
    sys.exit(1)

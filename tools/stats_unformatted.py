# -*- coding: utf-8 -*-
r"""
How many DB rows are outside the Russian plate format, and how they break
down by passage length and read confidence. Use this to set the short-passage
cutoff from data rather than by guesswork.
Run: C:\\anpr\\venv\\Scripts\\python.exe C:\\anpr\\tools\\stats_unformatted.py

Note: this estimate is optimistic. The live filter requires AGREEMENT across
frames (how many frames read exactly the same string), while the DB only
stores the total frame count of the passage. The real filter will drop at
least as many rows as this report shows.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plate_ru

DB = os.environ.get("ANPR_DB", r"C:\\anpr\\data\\anpr.sqlite")
MIN_FRAMES = int(os.environ.get("MIN_FRAMES", "5"))
MIN_CONF = float(os.environ.get("MIN_CONF", "0.75"))

con = sqlite3.connect(DB)
rows = con.execute("SELECT plate, IFNULL(frames,1), IFNULL(confidence,0) FROM plates").fetchall()
con.close()

total = len(rows)
bad = [(p, f, c) for p, f, c in rows if not plate_ru.coerce(p)]
drop = [(p, f, c) for p, f, c in bad
        if not plate_ru.pick_unformatted([(p, c)] * f, MIN_FRAMES, MIN_CONF)]

print("total rows: %d, outside RU format: %d (%.1f%%)" % (total, len(bad), 100.0 * len(bad) / max(total, 1)))
print("threshold frames>=%d and conf>=%.2f would drop: %d (%.1f%% of the whole DB)"
      % (MIN_FRAMES, MIN_CONF, len(drop), 100.0 * len(drop) / max(total, 1)))
print("would remain outside format: %d" % (len(bad) - len(drop)))
print("\n-- would have been dropped (20 examples) --")
for p, f, c in sorted(drop, key=lambda r: -r[2])[:20]:
    print("  %-12s frames=%-4d conf=%.2f" % (p, f, c))
print("\n-- outside format but would survive (20 examples) --")
for p, f, c in sorted(set(bad) - set(drop), key=lambda r: -r[1])[:20]:
    print("  %-12s frames=%-4d conf=%.2f" % (p, f, c))

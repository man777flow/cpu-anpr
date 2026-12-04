# -*- coding: utf-8 -*-
r"""
Frequency of three-digit region codes among strings that otherwise fit a
Russian plate (letter-3digits-2letters + 3 digits). A real issued code
shows up often; OCR noise shows up a handful of times. Use this to decide
what belongs in REGIONS3 from camera data, not from memory.
Run: C:\\anpr\\venv\\Scripts\\python.exe C:\\anpr\\tools\\region_freq.py
"""
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plate_ru

DB = os.environ.get("ANPR_DB", r"C:\\anpr\\data\\anpr.sqlite")
PAT = re.compile("^([%s])(\\d{3})([%s]{2})(\\d{3})$" % (plate_ru.LETTERS, plate_ru.LETTERS))

con = sqlite3.connect(DB)
rows = con.execute("SELECT plate, IFNULL(raw,''), IFNULL(frames,1) FROM plates").fetchall()
con.close()

freq, frames_sum = {}, {}
for plate, raw, fr in rows:
    for s in (plate, raw):
        m = PAT.match((s or "").upper())
        if not m:
            continue
        code = m.group(4)
        freq[code] = freq.get(code, 0) + 1
        frames_sum[code] = frames_sum.get(code, 0) + fr
        break

print("code | rows | total frames | in REGIONS3")
for code, n in sorted(freq.items(), key=lambda kv: -kv[1]):
    if n < 2:
        continue
    print("%s | %5d | %6d | %s" % (code, n, frames_sum[code], "yes" if code in plate_ru.REGIONS3 else "NO"))

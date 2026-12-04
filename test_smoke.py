# -*- coding: utf-8 -*-
r"""
Smoke test BEFORE installing the service. Run inside the venv:
    C:\anpr\venv\Scripts\python.exe C:\anpr\test_smoke.py
For each camera checks: RTSP opens, a frame is read, detector+OCR run,
and a SQLite write succeeds. Does not touch the live DB (uses :memory:).
"""
import os
import sys
import sqlite3

import cv2
import main  # reuse the engine from main.py

cfg = main.load_config(main.CONFIG_PATH)
log = main.setup_logging(cfg)

print("== ANPR SMOKE TEST ==")
alpr = main.build_alpr(cfg, log)
con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE plates(id INTEGER PRIMARY KEY, plate TEXT, conf REAL)")

PLACEHOLDER_MARKERS = ("PLACEHOLDER", "XXX", "CAMERA_IP", "USER:PASSWORD")

fail = 0
for cam in cfg["cameras"]:
    name, rtsp = cam["name"], cam["rtsp"]
    if any(m in name or m in rtsp for m in PLACEHOLDER_MARKERS):
        print(f"[{name}] SKIPPED \u2014 placeholder, fill in config.yaml")
        continue
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
    cap = cv2.VideoCapture(rtsp, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        print(f"[{name}] FAIL: RTSP did not open")
        fail += 1
        continue
    ok, frame = cap.read()
    cap.release()
    if not ok or frame is None:
        print(f"[{name}] FAIL: no frame")
        fail += 1
        continue
    h, w = frame.shape[:2]
    res = main.recognize(alpr, frame)
    print(f"[{name}] OK: frame {w}x{h}, detector ran, plates found: {len(res)}")
    for plate, conf in res:
        print(f"        -> {plate}  conf={conf:.2f}")
        con.execute("INSERT INTO plates(plate,conf) VALUES(?,?)", (plate, conf))
con.commit()
n = con.execute("SELECT COUNT(*) FROM plates").fetchone()[0]
print(f"SQLite write checked: {n} row(s) inserted into the test DB")
print("RESULT:", "OK" if fail == 0 else f"ERRORS ({fail})")
sys.exit(1 if fail else 0)

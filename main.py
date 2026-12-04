# -*- coding: utf-8 -*-
"""
ANPR service: license-plate recognition on several RTSP cameras.
One thread per camera: RTSP capture with reconnect, FPS throttling, plate
detection+OCR, a SQLite write, and a snapshot. Logging with rotation.

Runs as a Windows service via NSSM (see install_service.ps1).
CPU build: detector+OCR from fast-alpr (ONNX Runtime), no GPU required.
"""
import os
import sys
import time
import queue
import signal
import sqlite3
import logging
import threading
from logging.handlers import RotatingFileHandler

import difflib

import cv2
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import plate_ru   # Russian-format normalization + voting over a passage

CONFIG_PATH = os.environ.get("ANPR_CONFIG", os.path.join(os.path.dirname(__file__), "config.yaml"))

_stop = threading.Event()

# how many distinct raw strings keep their best frame (a 1080p frame is ~6 MB in RAM)
BY_RAW_SLOTS = 4

# row label when a vehicle was seen but the plate was not read (the web UI draws it separately)
UNKNOWN_KIND = "не опознан"


# ------------------------- config / infrastructure -------------------------

def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def setup_logging(cfg):
    log_path = cfg["paths"]["log"]
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logger = logging.getLogger("anpr")
    logger.setLevel(getattr(logging, cfg["logging"].get("level", "INFO")))
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(message)s")
    fh = RotatingFileHandler(
        log_path, maxBytes=cfg["logging"]["max_bytes"],
        backupCount=cfg["logging"]["backups"], encoding="utf-8",
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    sh = logging.StreamHandler(sys.stdout)  # NSSM captures stdout into its own log
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    return logger


def init_db(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.execute("""
        CREATE TABLE IF NOT EXISTS plates (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            ts         TEXT NOT NULL,
            camera     TEXT NOT NULL,
            plate      TEXT NOT NULL,
            confidence REAL NOT NULL,
            frame_path TEXT
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS idx_plates_ts ON plates(ts)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_plates_plate ON plates(plate)")
    # A row is a PASSAGE, not a frame. raw keeps the best raw OCR string —
    # a rare format (moto / diplomatic / transit) is not normalized, but is not lost.
    have = {r[1] for r in con.execute("PRAGMA table_info(plates)")}
    for col, ddl in (("raw", "TEXT"), ("frames", "INTEGER"), ("kind", "TEXT")):
        if col not in have:
            con.execute("ALTER TABLE plates ADD COLUMN %s %s" % (col, ddl))
    con.commit()
    return con


# ------------------------- ANPR engine -------------------------

def build_alpr(cfg, log):
    """
    Primary path — fast-alpr (YOLO plate-frame detector + OCR, all ONNX, CPU).
    Why: a single CPU pipeline out of the box, no torch at runtime, models download themselves.
    If import/init fails — raise a clear error with a hint (see README).
    """
    try:
        from fast_alpr import ALPR
    except Exception as e:
        raise RuntimeError(
            "fast-alpr is not installed or failed to import (%s). "
            "Fallback: ultralytics YOLO (plate detector) + a separate OCR — see README." % e
        )
    # OCR model comes from the config. A sample-frame benchmark (tools/bench3.py)
    # favoured cct-xs-v2-global: 24.7% clean reads vs 13.6% for the european model,
    # conf 0.89 vs 0.69, same speed, and more stable between frames.
    model = cfg["ocr"].get("model", "cct-xs-v2-global-model")
    alpr = ALPR(
        detector_model="yolo-v9-t-384-license-plate-end2end",
        ocr_model=model,
    )
    log.info("fast-alpr initialized (CPU/ONNX), OCR model: %s", model)
    return alpr


def recognize(alpr, frame):
    """Return a list of (plate:str, conf:float) for the frame."""
    out = []
    for r in alpr.predict(frame):
        text = getattr(getattr(r, "ocr", None), "text", None)
        conf = getattr(getattr(r, "ocr", None), "confidence", 0.0)
        # v2 models return a per-character list — take the mean
        if isinstance(conf, (list, tuple)):
            conf = sum(conf) / len(conf) if conf else 0.0
        if text:
            out.append((text.strip().upper(), float(conf or 0.0)))
    return out


# ------------------------- camera thread -------------------------

class CameraWorker(threading.Thread):
    def __init__(self, cam_cfg, cfg, alpr, writer_q, log):
        super().__init__(name=cam_cfg["name"], daemon=True)
        self.name_ = cam_cfg["name"]
        self.rtsp = cam_cfg["rtsp"]
        self.roi = cam_cfg.get("roi")
        self.cfg = cfg
        self.alpr = alpr
        self.writer_q = writer_q
        self.log = log
        self._last_seen = {}   # plate -> ts, for dedup
        # current-passage buffer: one vehicle yields 3-8 frames, written as ONE row
        self._buf = []
        self._last_det = 0.0
        self._passage_start = 0.0   # name is NOT _started: that attribute belongs to threading.Thread
        self._best = (0.0, None, None)   # conf, frame, raw string
        # best frame SEPARATELY per raw string: an out-of-format row wins by
        # frame agreement, and must be stored with a snapshot of that same string,
        # not a random high-confidence spike.
        # Few slots — 1080p frames stay in RAM; a winner quickly accumulates frequency.
        self._by_raw = {}                # string -> [frame count, max conf, frame]
        self._last_unknown = 0.0         # when the last "unrecognized" row was written
        self._frames_seen = 0            # frames with a readable plate (detections can be more)
        self._frame_ts = 0.0             # timestamp of the last processed frame
        self._wrote_in_run = False       # this continuous observation already has a row

    def _open(self):
        # FFMPEG backend + prefer TCP (more stable than UDP on dropouts)
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
        cap = cv2.VideoCapture(self.rtsp, cv2.CAP_FFMPEG)
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        return cap

    def _crop_roi(self, frame):
        if not self.roi:
            return frame
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = self.roi
        return frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]

    @staticmethod
    def _same_car(a, b):
        """
        Are two readings the same vehicle (OCR jitter) rather than two cars?
        A000TA77 / B000TA77 / A000TA7 — one stationary car; A000TA77 and K000AA75 are not.
        """
        if not a or not b or min(len(a), len(b)) < 6:
            return False
        return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85

    def _collect(self, plate_raw, conf, frame, frame_ts=None):
        """A frame of the current passage into the buffer. Nothing is written to the DB yet."""
        now = time.time()
        # The frame counter lives from gap to gap, NOT from slice to slice:
        # cutting on passage_max_sec would split one stationary vehicle, and the
        # tail would fall short of the "unrecognized" threshold. The boundary is
        # a real detection gap.
        if self._last_det and now - self._last_det > self.cfg["ocr"].get("passage_gap_sec", 3.0):
            # the gap may surface here before run() sees it (slow OCR, sparse
            # sampling) — close the previous passage ourselves, otherwise the first
            # frame of a new car would be appended to someone else's buffer
            self._flush()
            self._frames_seen, self._frame_ts, self._wrote_in_run = 0, 0.0, False
        if not self._buf:
            self._passage_start = now
        # one video frame can contain several plates: count frames by timestamp
        if frame_ts is not None and frame_ts != self._frame_ts:
            self._frame_ts = frame_ts
            self._frames_seen += 1
        self._buf.append((plate_raw, conf))
        self._last_det = now
        if conf > self._best[0]:
            self._best = (conf, frame, plate_raw)

        plate_ru.remember_frame(self._by_raw, plate_raw, conf, frame, BY_RAW_SLOTS)
        # a bumper-to-bumper queue produces a continuous detection stream with no
        # gaps. A duration cap splits it into rows, otherwise several vehicles
        # collapse into one plate and the rest are lost.
        if now - self._passage_start >= self.cfg["ocr"].get("passage_max_sec", 8.0):
            self._flush(forced=True)

    def _flush(self, forced=False):
        """
        The passage ended: reduce all frames to ONE plate (per-character voting
        inside the Russian format) and write a single row. Writing every frame
        used to produce 6-8 mutant rows per vehicle
        (A000ZA77 / A0001A77 / A000AV7 / ...).
        """
        if not self._buf:
            return
        buf, (best_conf, best_frame, best_raw) = self._buf, self._best
        by_raw, frames_seen = self._by_raw, self._frames_seen
        self._buf, self._best, self._passage_start = [], (0.0, None, None), 0.0
        self._by_raw = {}

        res = plate_ru.vote(buf)
        # forced = closed by the duration cap, so the vehicle is still in frame.
        # If this slice did not fit the Russian format — do not add a junk row
        # next to a valid row of the same vehicle (e.g. synthetic A000AMT / A000AMW
        # next to the correct A000AM77).
        # An out-of-format passage is stored as raw text only on an agreeing read:
        # junk (`___0`, `000000`, `XXXX00`) lasts 1-4 frames and scatters across strings.
        # The same threshold applies to a normal close and to a duration-cap close:
        # dropping a forced out-of-format slice would lose a rare plate that stays
        # in frame longer than passage_max_sec.
        if res:
            plate, conf, kind = res["plate"], res["conf"], res["kind"]
        else:
            raw_pick = plate_ru.pick_unformatted(
                buf,
                self.cfg["ocr"].get("unformatted_min_frames", 5),
                self.cfg["ocr"].get("unformatted_min_conf", 0.75))
            if raw_pick:
                # raw = the winning string itself; the frame is its best frame,
                # otherwise the row would show a snapshot of a different spike.
                # No frame of its own — write without a picture rather than the wrong car.
                plate, conf, kind = raw_pick[0], raw_pick[1], None
                best_raw = plate
                slot = by_raw.get(plate)
                best_frame = slot[2] if slot else None
            else:
                self.log.info("[%s] out-of-format passage did not settle: %s conf=%.2f frames=%d%s",
                              self.name_, best_raw, best_conf, len(buf),
                              " (duration cap)" if forced else "")
                # A vehicle was seen, the plate was not read. Do not fill the DB
                # with mutants, but do not drop the passage either: ONE
                # "unrecognized" row with the best frame — a person can look at the picture.
                # A duration-cap close means the vehicle is still in frame: the next
                # slice may yet become a plate, and then one passage would get two
                # rows — "unrecognized" and the real plate (dedup will not merge them).
                # Wait for the end of the passage.
                if forced:
                    return
                # a plate for this same vehicle may already have been written by a
                # previous duration-cap slice — then an unreadable tail must not
                # add an "unrecognized" row
                if self._wrote_in_run:
                    return
                # count FRAMES, not detections: one frame can contain several plates,
                # and the threshold would be met in two frames
                if frames_seen < self.cfg["ocr"].get("unknown_min_frames", 5):
                    return
                # a wider dedup window of its own: unrecognized rows cannot be told
                # apart, and a noisy scene would otherwise emit one every dedup_window_sec
                unk_win = self.cfg["ocr"].get("unknown_dedup_sec", 180)
                if time.time() - self._last_unknown < unk_win:
                    return
                plate, conf, kind = "", best_conf, UNKNOWN_KIND

        now = time.time()
        win = self.cfg["ocr"]["dedup_window_sec"]
        if now - self._last_seen.get(plate, 0) < win:
            return                                   # the same vehicle is still in frame
        # a stationary vehicle is closed by the cap every 8 s and is read slightly
        # differently each time (A000TA77 / B000TA77 / A000TA7) — exact dedup
        # misses it, so compare fuzzily
        for seen_plate, seen_ts in list(self._last_seen.items()):
            if now - seen_ts < win and self._same_car(plate, seen_plate):
                self._last_seen[seen_plate] = now
                return
        self._last_seen = {p: t for p, t in self._last_seen.items() if now - t < win * 4}
        self._last_seen[plate] = now

        if kind == UNKNOWN_KIND:
            self._last_unknown = now       # shift the window only if a row is actually written

        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        fname = "%s_%s_%s.jpg" % (self.name_, time.strftime("%Y%m%d_%H%M%S"),
                                  "".join(ch for ch in plate if ch.isalnum()) or "unknown")
        fpath = os.path.join(self.cfg["paths"]["frames"], fname)
        try:
            os.makedirs(self.cfg["paths"]["frames"], exist_ok=True)
            # imwrite silently returns False (no space, bad path) — do not store
            # a path to a missing file, or the web UI would show a broken thumbnail
            if best_frame is None or not cv2.imwrite(fpath, best_frame):
                fpath = None
        except Exception as e:
            self.log.warning("[%s] did not save frame: %s", self.name_, e)
            fpath = None
        self._wrote_in_run = True
        self.writer_q.put((ts, self.name_, plate, conf, fpath, best_raw, len(buf), kind))
        self.log.info("[%s] passage: %s (%s) conf=%.2f frames=%d raw=%s",
                      self.name_, plate, kind or "NOT RU FORMAT", conf, len(buf), best_raw)

    def run(self):
        backoff = self.cfg["capture"]["reconnect_min_sec"]
        bmax = self.cfg["capture"]["reconnect_max_sec"]
        target_fps = self.cfg["capture"]["target_fps"]
        min_conf = self.cfg["ocr"]["min_confidence"]
        passage_gap = self.cfg["ocr"].get("passage_gap_sec", 3.0)
        frame_interval = 1.0 / max(target_fps, 0.1)

        while not _stop.is_set():
            cap = self._open()
            if not cap or not cap.isOpened():
                self.log.warning("[%s] RTSP did not open, reconnect in %ss", self.name_, backoff)
                if cap:
                    cap.release()
                _stop.wait(backoff)
                backoff = min(backoff * 2, bmax)
                continue

            self.log.info("[%s] RTSP connected", self.name_)
            # after a drop the frame already shows another vehicle: do not inherit the counter
            self._frames_seen, self._frame_ts, self._last_det = 0, 0.0, 0.0
            self._wrote_in_run = False
            backoff = self.cfg["capture"]["reconnect_min_sec"]
            last_proc = 0.0
            fails = 0

            while not _stop.is_set():
                # grab() cheaply pulls a frame from the buffer; decode (retrieve) only on the timer
                if not cap.grab():
                    fails += 1
                    if fails >= 30:
                        self.log.warning("[%s] stream dropped, reconnecting", self.name_)
                        break
                    _stop.wait(0.1)
                    continue
                fails = 0
                now = time.time()
                if now - last_proc < frame_interval:
                    continue
                last_proc = now
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    continue
                try:
                    region = self._crop_roi(frame)
                    for plate, conf in recognize(self.alpr, region):
                        if conf >= min_conf:
                            self._collect(plate, conf, frame, now)
                    # the vehicle left the frame — close the passage and write the result
                    if self._buf and now - self._last_det > passage_gap:
                        self._flush()
                except Exception as e:
                    self.log.exception("[%s] recognition error: %s", self.name_, e)

            cap.release()
            self._flush()          # a stream drop must not eat an unclosed passage
        self._flush()
        self.log.info("[%s] thread stopped", self.name_)


# ------------------------- DB writer (one thread, no connection races) -------------------------

def purge_old(cfg, log):
    """Retention: delete rows and frames older than retention_days (to keep the disk in check)."""
    days = int(cfg.get("retention_days", 90))
    cutoff_ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - days * 86400))
    cutoff_epoch = time.time() - days * 86400
    con = sqlite3.connect(cfg["paths"]["db"])
    try:
        for (fp,) in con.execute("SELECT frame_path FROM plates WHERE ts < ?", (cutoff_ts,)).fetchall():
            if fp and os.path.exists(fp):
                try:
                    os.remove(fp)
                except OSError:
                    pass
        cur = con.execute("DELETE FROM plates WHERE ts < ?", (cutoff_ts,))
        con.commit()
        deleted = cur.rowcount
    finally:
        con.close()
    # also drop orphan frames by file mtime (in case DB and disk drifted)
    orphan = 0
    fdir = cfg["paths"]["frames"]
    if os.path.isdir(fdir):
        for name in os.listdir(fdir):
            p = os.path.join(fdir, name)
            try:
                if os.path.isfile(p) and os.path.getmtime(p) < cutoff_epoch:
                    os.remove(p)
                    orphan += 1
            except OSError:
                pass
    if deleted or orphan:
        log.info("retention: deleted %d rows, %d frames (older than %d days)", deleted, orphan, days)


def retention_loop(cfg, log):
    """Run retention at startup and then every 6 hours."""
    while not _stop.is_set():
        try:
            purge_old(cfg, log)
        except Exception as e:
            log.exception("retention: error: %s", e)
        _stop.wait(6 * 3600)


def db_writer(con, writer_q, log):
    while not (_stop.is_set() and writer_q.empty()):
        try:
            row = writer_q.get(timeout=0.5)
        except queue.Empty:
            continue
        try:
            con.execute(
                "INSERT INTO plates(ts,camera,plate,confidence,frame_path,raw,frames,kind)"
                " VALUES (?,?,?,?,?,?,?,?)", row
            )
            con.commit()
        except Exception as e:
            log.exception("DB write error: %s", e)


# ------------------------- main -------------------------

def main():
    cfg = load_config(CONFIG_PATH)
    log = setup_logging(cfg)
    log.info("ANPR start, config: %s", CONFIG_PATH)

    def _sig(signum, _frame):
        log.info("got signal %s — stopping", signum)
        _stop.set()
    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    con = init_db(cfg["paths"]["db"])
    writer_q = queue.Queue(maxsize=1000)
    alpr = build_alpr(cfg, log)

    wt = threading.Thread(target=db_writer, args=(con, writer_q, log), name="db-writer", daemon=True)
    wt.start()

    rt = threading.Thread(target=retention_loop, args=(cfg, log), name="retention", daemon=True)
    rt.start()

    workers = [CameraWorker(c, cfg, alpr, writer_q, log) for c in cfg["cameras"]]
    for w in workers:
        w.start()
        log.info("camera thread started: %s", w.name_)

    while not _stop.is_set():
        _stop.wait(1.0)

    for w in workers:
        w.join(timeout=10)
    wt.join(timeout=10)
    con.close()
    log.info("ANPR stopped cleanly")


if __name__ == "__main__":
    main()

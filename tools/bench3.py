# -*- coding: utf-8 -*-
"""
Benchmark OCR models from fast-plate-ocr against the european baseline
on a local sample of saved frames (does not touch a live capture pipeline).
Metrics: fit% — share of reads that fit the Russian plate format;
clean% — fitted without symbol repair.
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import yaml
from fast_alpr import ALPR
from plate_ru import coerce

OUT = open(r"C:\anpr\logs\bench3.txt", "w", encoding="utf-8")


def say(msg):
    OUT.write(msg + "\n")
    OUT.flush()


CFG = r"C:\anpr\config.yaml"
DETECTOR = "yolo-v9-t-384-license-plate-end2end"
MODELS = [
    "european-plates-mobile-vit-v2-model",   # baseline for comparison
    "global-plates-mobile-vit-v2-model",
    "cct-s-v2-global-model",
    "cct-xs-v2-global-model",
]


def crop_roi(frame, roi):
    if not roi:
        return frame
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = roi
    return frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]


def bench(model, frames, roi):
    try:
        alpr = ALPR(detector_model=DETECTOR, ocr_model=model)
    except Exception as e:
        say("  %-38s UNAVAILABLE: %s" % (model, str(e)[:150]))
        return
    total = fit = clean = 0
    conf_sum = 0.0
    samples = []
    t0 = time.time()
    for path in frames:
        frame = cv2.imread(path)
        if frame is None:
            continue
        for r in alpr.predict(crop_roi(frame, roi)):
            text = getattr(getattr(r, "ocr", None), "text", None)
            if not text:
                continue
            text = text.strip().upper()
            total += 1
            c = getattr(getattr(r, "ocr", None), "confidence", 0.0) or 0.0
            # newer models return per-character confidence — average it
            conf_sum += float(sum(c) / len(c)) if isinstance(c, (list, tuple)) and c else float(c or 0.0)
            got = coerce(text)
            if got:
                fit += 1
                if got[2] == 0:
                    clean += 1
            if len(samples) < 6:
                samples.append(text)
    if not total:
        say("  %-38s detections 0" % model)
        return
    say("  %-38s detections %4d | fit %5.1f%% | clean %5.1f%% | conf %.2f | %.2f s/frame"
        % (model, total, 100.0 * fit / total, 100.0 * clean / total,
           conf_sum / total, (time.time() - t0) / len(frames)))
    say("      samples: %s" % ", ".join(samples))


def main():
    cfg = yaml.safe_load(open(CFG, "r", encoding="utf-8"))
    roi = cfg["cameras"][0].get("roi")
    frames = sorted(glob.glob(os.path.join(cfg["paths"]["frames"], "*.jpg")))[-80:]
    say("frames: %d" % len(frames))
    for m in MODELS:
        bench(m, frames, roi)


if __name__ == "__main__":
    main()

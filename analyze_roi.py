# -*- coding: utf-8 -*-
# Compute a passage-zone ROI from plate boxes on already saved frames.
import glob, cv2, logging, main
logging.disable(logging.INFO)
cfg = main.load_config(main.CONFIG_PATH)
alpr = main.build_alpr(cfg, logging.getLogger("x"))
frames = sorted(glob.glob(r"C:\anpr\data\frames\*.jpg"))[-80:]
xs1=[]; ys1=[]; xs2=[]; ys2=[]; n=0
for fp in frames:
    img = cv2.imread(fp)
    if img is None:
        continue
    h, w = img.shape[:2]
    for r in alpr.predict(img):
        d = getattr(r, "detection", None)
        bb = getattr(d, "bounding_box", None)
        if bb is None:
            continue
        xs1.append(bb.x1/w); ys1.append(bb.y1/h); xs2.append(bb.x2/w); ys2.append(bb.y2/h); n += 1
if n == 0:
    print("NO_BOXES frames=%d" % len(frames)); raise SystemExit
m = 0.08  # 8% of the frame as padding around the box cloud
rx1 = max(0.0, min(xs1)-m); ry1 = max(0.0, min(ys1)-m)
rx2 = min(1.0, max(xs2)+m); ry2 = min(1.0, max(ys2)+m)
print("frames=%d boxes=%d" % (len(frames), n))
print("plate x: %.3f..%.3f  y: %.3f..%.3f" % (min(xs1), max(xs2), min(ys1), max(ys2)))
print("ROI=[%.3f, %.3f, %.3f, %.3f]" % (rx1, ry1, rx2, ry2))

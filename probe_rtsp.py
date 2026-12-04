# -*- coding: utf-8 -*-
"""Probe typical RTSP URL paths for a camera.

Host and credentials come from flags or environment variables — nothing is hardcoded.

  python probe_rtsp.py --ip CAMERA_IP --user USER --password PASSWORD
  CAMERA_IP=... RTSP_USER=... RTSP_PASSWORD=... python probe_rtsp.py
"""
import argparse
import os
import sys

import cv2

PLACEHOLDERS = {"CAMERA_IP", "USER", "PASSWORD", ""}


def parse_args():
    p = argparse.ArgumentParser(description="Probe typical RTSP paths for a camera.")
    p.add_argument(
        "--ip",
        default=os.environ.get("CAMERA_IP", "CAMERA_IP"),
        help="Camera host or IP (or set CAMERA_IP)",
    )
    p.add_argument(
        "--user",
        default=os.environ.get("RTSP_USER", "USER"),
        help="RTSP username (or set RTSP_USER)",
    )
    p.add_argument(
        "--password",
        default=os.environ.get("RTSP_PASSWORD", "PASSWORD"),
        help="RTSP password (or set RTSP_PASSWORD)",
    )
    p.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("RTSP_PORT", "554")),
        help="RTSP port (or set RTSP_PORT), default 554",
    )
    return p.parse_args()


def main():
    args = parse_args()
    if args.ip in PLACEHOLDERS or args.user in PLACEHOLDERS or args.password in PLACEHOLDERS:
        print("Set the camera host and credentials first, e.g.:", file=sys.stderr)
        print("  python probe_rtsp.py --ip CAMERA_IP --user USER --password PASSWORD", file=sys.stderr)
        print("  CAMERA_IP=... RTSP_USER=... RTSP_PASSWORD=... python probe_rtsp.py", file=sys.stderr)
        return 2

    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
    paths = [
        "/cam/realmonitor?channel=1&subtype=0",      # Dahua main
        "/cam/realmonitor?channel=1&subtype=1",      # Dahua sub
        "/Streaming/Channels/101",                   # Hikvision main
        "/Streaming/Channels/102",                   # Hikvision sub
        "/h264/ch1/main/av_stream",                  # Hikvision older
        "/live/main", "/live/ch0", "/11", "/12", "/0", "/1",
        # XiongMai: user and password are part of the path
        "/user=%s_password=%s_channel=1_stream=0.sdp" % (args.user, args.password),
    ]
    for pt in paths:
        url = "rtsp://%s:%s@%s:%d%s" % (args.user, args.password, args.ip, args.port, pt)
        cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        ok = cap.isOpened()
        fr = False
        sz = ""
        if ok:
            r, f = cap.read()
            if r and f is not None:
                fr = True
                sz = "%dx%d" % (f.shape[1], f.shape[0])
        cap.release()
        print(("OPEN " if ok else "---- ") + ("FRAME " + sz if fr else "noframe") + "  " + pt)
    return 0


if __name__ == "__main__":
    sys.exit(main())

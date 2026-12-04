# cpu-anpr

CPU-only license-plate recognition for RTSP / TRASSIR camera streams.

The service reads camera RTSP feeds, detects plates with YOLOv9, runs OCR, votes frame readings into a single Russian-format plate per passage, stores results in SQLite, and serves a LAN web UI for search. A GPU is not required (ONNX Runtime on CPU). The pipeline is independent of a TRASSIR license: it talks to cameras over RTSP.

## Features

- RTSP capture with automatic reconnect (exponential backoff) and per-channel FPS throttling
- YOLOv9 plate-frame detection and OCR via **fast-alpr** (ONNX, CPU)
- Optional ROI so only the passage zone is processed
- Passage-level voting: several frames of one vehicle become one row, fitted to the Russian plate format (GOST R 50577)
- SQLite history with a frame snapshot, log rotation, and retention (default 90 days)
- Windows services via NSSM (`ANPR` and `ANPR-Web`)
- Flask + waitress web UI on the LAN (default port 8080): partial-plate search and thumbnails

## Install (Windows, PowerShell as Administrator)

```powershell
# 1. Put the code in C:\anpr\
# 2. Copy config.example.yaml to config.yaml and set your RTSP URLs / ROI
# 3. Create the environment
powershell -ExecutionPolicy Bypass -File C:\anpr\setup_env.ps1
# 4. Smoke-test (skips cameras still set to placeholders)
C:\anpr\venv\Scripts\python.exe C:\anpr\test_smoke.py
# 5. Register the services
powershell -ExecutionPolicy Bypass -File C:\anpr\install_service.ps1
powershell -ExecutionPolicy Bypass -File C:\anpr\install_web.ps1
```

## Configuration

All settings live in `config.yaml` (copy from `config.example.yaml`): camera RTSP URLs, ROI, confidence threshold, DB / log / frame paths, `retention_days`, and target FPS. Nothing is hardcoded in the source.

To find a working RTSP path for an unfamiliar camera:

```text
python probe_rtsp.py --ip CAMERA_IP --user USER --password PASSWORD
```

You can also set `CAMERA_IP`, `RTSP_USER`, and `RTSP_PASSWORD`. To estimate a passage-zone ROI from already saved frames: `python analyze_roi.py`.

## Services and data

```powershell
Get-Service ANPR, ANPR-Web
C:\anpr\nssm\nssm.exe restart ANPR      # apply config.yaml changes
```

Data: `C:\anpr\data\anpr.sqlite` (table `plates`), frames in `C:\anpr\data\frames\`. Logs: `C:\anpr\logs\anpr.log` (10 MB × 5 rotation). Web UI: `http://<server-ip>:8080`.

To add a camera, append a `{name, rtsp, roi}` block under `cameras:` in `config.yaml` and run `nssm restart ANPR`.

## Stack

Python 3.11 · OpenCV · fast-alpr (YOLOv9 + ONNX OCR) · torch CPU · Flask + waitress · NSSM · SQLite.

## На русском

**cpu-anpr** — распознавание автомобильных номеров на CPU для потоков RTSP / камер TRASSIR. Сервис читает RTSP, детектирует рамку номера (YOLOv9), делает OCR, сводит кадры одного проезда в одну запись в формате РФ, пишет результат в SQLite и отдаёт веб-поиск по локальной сети. Видеокарта не нужна.

Установка и все параметры — в разделах выше. Шаблон настроек: `config.example.yaml` (скопировать в `config.yaml` и подставить свои RTSP/ROI). Подбор пути камеры: `python probe_rtsp.py --ip CAMERA_IP --user USER --password PASSWORD`.

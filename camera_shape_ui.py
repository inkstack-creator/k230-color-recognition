"""K230 ST7701 800x480 touch camera. Run in IDE before installing as main.py."""
import os
import time
import gc
import image
from machine import TOUCH
from media.sensor import Sensor
from media.display import Display
from media.media import MediaManager

import json

CONFIG_PATH = "/sdcard/camera_config.json"
DEFAULT_CONFIG = {'photo_dir': '/data/photos', 'pixels_threshold': 300, 'area_threshold': 300, 'blue_min_fill': 0.8, 'thresholds': {'RED': [20, 100, 20, 127, 0, 127], 'YELLOW': [55, 100, -20, 10, 40, 127], 'BLUE': [15, 85, -30, 70, -128, -20], 'GREEN': [20, 90, -128, -10, 0, 80]}}


def load_config():
    try:
        with open(CONFIG_PATH, "r") as source:
            cfg = json.load(source)
        folder = cfg["photo_dir"]
        if not isinstance(folder, str) or not folder.startswith("/data/"):
            raise ValueError("photo_dir must be under /data")
        if any(part in ("", ".", "..") for part in folder[1:].split("/")):
            raise ValueError("invalid photo_dir")
        for key in ("pixels_threshold", "area_threshold"):
            if type(cfg[key]) is not int or cfg[key] < 1:
                raise ValueError("invalid " + key)
        if not 0 < cfg["blue_min_fill"] <= 1:
            raise ValueError("invalid blue_min_fill")
        for name in ("RED", "YELLOW", "BLUE", "GREEN"):
            values = cfg["thresholds"][name]
            if len(values) != 6 or any(type(v) is not int for v in values):
                raise ValueError("invalid threshold: " + name)
            for i, low, high in ((0, 0, 100), (2, -128, 127), (4, -128, 127)):
                if not low <= values[i] <= values[i+1] <= high:
                    raise ValueError("invalid threshold range: " + name)
        print("CONFIG LOADED:", CONFIG_PATH)
        return cfg
    except Exception as error:
        print("CONFIG FALLBACK: using defaults:", error)
        return DEFAULT_CONFIG


def ensure_directory(folder):
    current = ""
    for part in folder.split("/"):
        if not part:
            continue
        current += "/" + part
        try:
            os.stat(current)
        except OSError:
            os.mkdir(current)


CONFIG = load_config()
PHOTO_DIR = CONFIG["photo_dir"]
WIDTH = 800
HEIGHT = 480
WHITE = (255, 255, 255)
DARK = (18, 24, 34)
BLUE = (25, 100, 185)
RED = (180, 45, 45)


def sync_storage():
    if hasattr(os, "sync"):
        os.sync()


def list_photos(legacy):
    folder = "/data" if legacy else PHOTO_DIR
    result = []
    for name in os.listdir(folder):
        if legacy:
            valid = name.startswith("count_") and name.lower().endswith(".jpg")
        else:
            valid = name.startswith("photo_") and name.lower().endswith(".jpg")
        if valid:
            result.append(folder + "/" + name)
    result.sort()
    return result


def text(canvas, x, y, value, size=24, color=WHITE):
    canvas.draw_string_advanced(x, y, size, value, color=color)


def button(canvas, box, label, color=BLUE):
    x, y, w, h = box
    canvas.draw_rectangle(x, y, w, h, color=color, fill=True)
    text(canvas, x + 14, y + max(2, (h - 28) // 2), label)


def inside(x, y, box):
    bx, by, bw, bh = box
    return bx <= x < bx + bw and by <= y < by + bh


CAPTURE = (300, 404, 200, 68)
ALBUM = (570, 404, 210, 68)
BACK = (10, 404, 150, 68)
PREV = (170, 404, 150, 68)
NEXT = (330, 404, 150, 68)
DELETE = (490, 404, 150, 68)
SOURCE = (650, 404, 140, 68)
CANCEL = (180, 270, 200, 68)
CONFIRM = (420, 270, 200, 68)



CSV_PATH = "/data/count_records.csv"
MODE = (10, 404, 200, 68)
HISTORY = (580, 4, 210, 36)


def shape_metrics(blob):
    corners = blob.min_corners()
    area_sum = 0
    for i in range(4):
        x1, y1 = corners[i]
        x2, y2 = corners[(i + 1) % 4]
        area_sum += x1 * y2 - x2 * y1
    area = abs(area_sum) / 2
    a = ((corners[1][0] - corners[0][0]) ** 2 +
         (corners[1][1] - corners[0][1]) ** 2) ** 0.5
    b = ((corners[2][0] - corners[1][0]) ** 2 +
         (corners[2][1] - corners[1][1]) ** 2) ** 0.5
    if area <= 0 or min(a, b) <= 0:
        return None
    return blob.pixels() / area, min(a, b) / max(a, b)


def matches_shape(name, blob):
    metrics = shape_metrics(blob)
    if metrics is None:
        return False
    rf, ar = metrics
    # Initial limits validated with the user's solid shapes and rotations.
    # These geometric gates do not identify every possible unrelated shape.
    if name == "RED":
        return 0.70 <= rf <= 0.90 and ar >= 0.80
    if name == "YELLOW":
        return 0.42 <= rf <= 0.65 and ar >= 0.65
    if name == "BLUE":
        return rf >= max(0.90, CONFIG["blue_min_fill"]) and ar >= 0.80
    if name == "GREEN":
        return (hasattr(blob, "convexity") and
                0.30 <= rf <= 0.85 and ar >= 0.75 and
                blob.convexity() < 0.97)
    return False


def detect(frame):
    rules = [
        ("RED", "RED CIRCLE", (255, 0, 0)),
        ("YELLOW", "YELLOW TRIANGLE", (255, 255, 0)),
        ("BLUE", "BLUE SQUARE", (0, 0, 255)),
        ("GREEN", "GREEN CROSS", (0, 255, 0)),
    ]
    counts = {"RED": 0, "YELLOW": 0, "BLUE": 0, "GREEN": 0}
    detections = []
    for name, label, color in rules:
        blobs = frame.find_blobs(
            [tuple(CONFIG["thresholds"][name])],
            pixels_threshold=CONFIG["pixels_threshold"],
            area_threshold=CONFIG["area_threshold"],
            merge=False
        )
        for blob in blobs:
            x, y, w, h = blob.x(), blob.y(), blob.w(), blob.h()
            if w < 20 or h < 20:
                continue
            # A clipped object cannot be checked as a complete shape.
            if x <= 1 or y <= 1 or x + w >= WIDTH - 1 or y + h >= HEIGHT - 1:
                continue
            if not matches_shape(name, blob):
                continue
            counts[name] += 1
            detections.append((x, y, w, h, label, color))
    # Finish measuring all colors before drawing colored overlays.
    result = tuple(counts[name] for name in ("RED", "YELLOW", "BLUE", "GREEN"))
    for x, y, w, h, label, color in detections:
        frame.draw_rectangle(x, y, w, h, color=color, thickness=3)
        text(frame, x, max(44, y - 25), label, 20, color)
    return result + (sum(result),)


def recent_records():
    rows = []
    try:
        with open(CSV_PATH, "r") as source:
            for line in source:
                parts = line.strip().split(",")
                if len(parts) == 7 and parts[0] != "time":
                    rows.append(parts)
                    rows = rows[-5:]
    except OSError:
        pass
    return rows


def save_detection(frame, result, sequence):
    while True:
        sequence += 1
        path = "/data/count_%06d.jpg" % sequence
        try:
            os.stat(path)
        except OSError:
            break
    frame.save(path)
    try:
        new_file = os.stat(CSV_PATH)[6] == 0
    except OSError:
        new_file = True
    try:
        with open(CSV_PATH, "a") as target:
            if new_file:
                target.write("time,red,yellow,blue,green,total,image\n")
            target.write("%d,%d,%d,%d,%d,%d,%s\n" % ((time.ticks_ms(),) + result + (path,)))
    except Exception:
        # Do not leave a photo with no corresponding record on a failed CSV write.
        os.remove(path)
        raise
    sync_storage()
    print("DETECTION SAVED:", path)
    return sequence


def run():
    sensor = None
    display_ready = False
    media_ready = False
    try:
        ensure_directory(PHOTO_DIR)
        sensor = Sensor()
        sensor.reset()
        sensor.set_pixformat(Sensor.RGB565)
        sensor.set_framesize(width=WIDTH, height=HEIGHT)
        Display.init(Display.ST7701, width=WIDTH, height=HEIGHT, to_ide=False)
        display_ready = True
        MediaManager.init()
        media_ready = True
        tp = TOUCH(0)
        sensor.run()
        canvas = image.Image(WIDTH, HEIGHT, image.RGB565)
        detection_mode = False
        record_sequence = 0
        for path in list_photos(True):
            try:
                record_sequence = max(record_sequence, int(path.rsplit("/", 1)[-1][6:-4]))
            except ValueError:
                pass
        # Include deleted-photo record numbers to avoid reusing their names.
        try:
            with open(CSV_PATH, "r") as source:
                for line in source:
                    try:
                        filename = line.strip().split(",")[-1].rsplit("/", 1)[-1]
                        record_sequence = max(record_sequence, int(filename[6:-4]))
                    except ValueError:
                        pass
        except OSError:
            pass
        page = "live"
        legacy = False
        photos = list_photos(legacy)
        index = max(0, len(photos) - 1)
        sequence = 0
        for path in list_photos(False):
            try:
                sequence = max(sequence, int(path.rsplit("/", 1)[-1][6:-4]))
            except ValueError:
                pass
        dirty = True
        held = False
        message = ""
        message_start = time.ticks_ms()
        while True:
            os.exitpoint()
            action = None
            capture_requested = False
            points = tp.read(1)
            if points:
                pt = points[0]
                active = pt.event in (0, TOUCH.EVENT_DOWN, TOUCH.EVENT_MOVE)
                if active and not held:
                    action = (pt.x, pt.y)
                held = active
            else:
                held = False

            if action:
                x, y = action
                if page == "live":
                    if inside(x, y, MODE):
                        detection_mode = not detection_mode
                        message = ""
                    elif detection_mode and inside(x, y, HISTORY):
                        page = "history"
                        dirty = True
                    elif inside(x, y, ALBUM):
                        photos = list_photos(legacy)
                        index = max(0, len(photos) - 1)
                        page = "album"
                        dirty = True
                    elif inside(x, y, CAPTURE):
                        capture_requested = True
                elif page == "history":
                    if inside(x, y, BACK):
                        page = "live"
                elif page == "confirm":
                    if inside(x, y, CANCEL):
                        page = "album"
                        dirty = True
                    elif inside(x, y, CONFIRM):
                        try:
                            path = photos[index]
                            os.remove(path)
                            sync_storage()
                            print("PHOTO DELETED:", path)
                            photos = list_photos(legacy)
                            index = min(index, max(0, len(photos) - 1))
                            message = "照片已删除"
                        except Exception as error:
                            print("DELETE ERROR:", error)
                            message = "删除失败，请查看终端"
                        page = "album"
                        dirty = True
                else:
                    if inside(x, y, BACK):
                        page = "live"
                        message = ""
                    elif inside(x, y, PREV) and photos:
                        index = (index - 1) % len(photos)
                        dirty = True
                    elif inside(x, y, NEXT) and photos:
                        index = (index + 1) % len(photos)
                        dirty = True
                    elif inside(x, y, DELETE) and photos:
                        page = "confirm"
                        dirty = True
                    elif inside(x, y, SOURCE):
                        legacy = not legacy
                        photos = list_photos(legacy)
                        index = max(0, len(photos) - 1)
                        message = ""
                        dirty = True

            if page == "live":
                frame = sensor.snapshot()
                if detection_mode:
                    result = detect(frame)
                    frame.draw_rectangle(0, 46, WIDTH, 34, color=DARK, fill=True)
                    text(frame, 12, 50, "红:%d 黄:%d 蓝:%d 绿:%d 总数:%d" % result)
                if capture_requested:
                    try:
                        if detection_mode:
                            record_sequence = save_detection(frame, result, record_sequence)
                            legacy = True
                            message = "识别照片已保存"
                        else:
                            while True:
                                sequence += 1
                                path = PHOTO_DIR + "/photo_%06d.jpg" % sequence
                                try:
                                    os.stat(path)
                                except OSError:
                                    break
                            frame.save(path)
                            sync_storage()
                            legacy = False
                            message = "已保存: photo_%06d.jpg" % sequence
                            print("PHOTO SAVED:", path)
                    except Exception as error:
                        message = "拍照失败，请查看终端"
                        print("PHOTO ERROR:", error)
                    message_start = time.ticks_ms()
                frame.draw_rectangle(0, 0, WIDTH, 44, color=DARK, fill=True)
                text(frame, 16, 8, "相机 | 识别已开启" if detection_mode else "相机 | 普通拍照")
                if detection_mode:
                    button(frame, HISTORY, "最近5条")
                frame.draw_rectangle(0, 396, WIDTH, 84, color=DARK, fill=True)
                button(frame, MODE, "关闭识别" if detection_mode else "开启识别")
                button(frame, CAPTURE, "拍照保存")
                button(frame, ALBUM, "打开相册")
                if message and time.ticks_diff(time.ticks_ms(), message_start) < 2500:
                    frame.draw_rectangle(0, 350, WIDTH, 42, color=DARK, fill=True)
                    text(frame, 14, 356, message)
                Display.show_image(frame)
            elif dirty:
                canvas.clear()
                if page == "history":
                    text(canvas, 24, 18, "最近5条识别记录", 30)
                    rows = recent_records()
                    if not rows:
                        text(canvas, 24, 130, "暂无识别记录")
                    for i, row in enumerate(rows):
                        y = 72 + i * 62
                        text(canvas, 24, y, "红:%s 黄:%s 蓝:%s 绿:%s 总数:%s" % tuple(row[1:6]))
                        text(canvas, 24, y + 27, row[6], 18)
                    button(canvas, BACK, "返回识别")
                elif page == "confirm":
                    text(canvas, 160, 110, "确定删除当前照片？", 32)
                    text(canvas, 120, 170, "删除后无法恢复。CSV 记录会保留。", 24)
                    text(canvas, 120, 210, photos[index].rsplit("/", 1)[-1], 24)
                    button(canvas, CANCEL, "取消")
                    button(canvas, CONFIRM, "确认删除", RED)
                else:
                    if photos:
                        try:
                            loaded = image.Image(photos[index])
                            decoded = loaded.to_rgb565()
                            scale = min(800 / decoded.width(), 340 / decoded.height())
                            px = max(0, int((800 - decoded.width() * scale) / 2))
                            py = 48 + max(0, int((340 - decoded.height() * scale) / 2))
                            canvas.draw_image(decoded, px, py, x_scale=scale, y_scale=scale)
                            del decoded, loaded
                            gc.collect()
                        except Exception as error:
                            print("PHOTO LOAD ERROR:", photos[index], error)
                            text(canvas, 60, 180, "照片读取失败，可翻页或返回", 28)
                        title = "%d/%d  %s" % (index + 1, len(photos), photos[index].rsplit("/", 1)[-1])
                    else:
                        title = "暂无照片"
                        text(canvas, 100, 180, "此相册暂无照片，返回相机拍一张吧", 28)
                    canvas.draw_rectangle(0, 0, WIDTH, 44, color=DARK, fill=True)
                    text(canvas, 12, 8, ("识别照片  " if legacy else "普通照片  ") + title)
                    button(canvas, BACK, "相机")
                    button(canvas, PREV, "上一张")
                    button(canvas, NEXT, "下一张")
                    button(canvas, DELETE, "删除", RED)
                    button(canvas, SOURCE, "切相册")
                Display.show_image(canvas)
                dirty = False
            time.sleep_ms(30)
    finally:
        if sensor is not None:
            try:
                sensor.stop()
            except Exception:
                pass
        if display_ready:
            Display.deinit()
        if media_ready:
            MediaManager.deinit()


run()

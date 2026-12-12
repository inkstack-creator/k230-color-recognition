"""Measure green shapes from CanMV IDE without changing main.py."""
import os
import time
import json
from media.sensor import Sensor
from media.display import Display
from media.media import MediaManager

threshold = (20, 90, -128, -10, 0, 80)
pixels_threshold = 300
area_threshold = 300
try:
    with open('/sdcard/camera_config.json', 'r') as source:
        config = json.load(source)
    threshold = tuple(config['thresholds']['GREEN'])
    pixels_threshold = config['pixels_threshold']
    area_threshold = config['area_threshold']
    print('Using GREEN threshold from camera_config.json')
except (OSError, ValueError, KeyError, TypeError) as error:
    print('Using default GREEN threshold:', error)


def measurements(blob):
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
    if area <= 0 or max(a, b) <= 0:
        return None
    return blob.pixels() / area, min(a, b) / max(a, b)


sensor = None
display_ready = False
media_ready = False
try:
    sensor = Sensor()
    sensor.reset()
    sensor.set_pixformat(Sensor.RGB565)
    sensor.set_framesize(width=800, height=480)
    Display.init(Display.ST7701, width=800, height=480, to_ide=False)
    display_ready = True
    MediaManager.init()
    media_ready = True
    sensor.run()
    last_print = time.ticks_ms()
    while True:
        os.exitpoint()
        frame = sensor.snapshot()
        blobs = frame.find_blobs([threshold], pixels_threshold=pixels_threshold,
                                 area_threshold=area_threshold, merge=False)
        blobs = [b for b in blobs if b.w() >= 20 and b.h() >= 20]
        label = 'No green shape detected'
        if blobs:
            blob = max(blobs, key=lambda b: b.pixels())
            if (blob.x() <= 1 or blob.y() <= 1 or
                    blob.x() + blob.w() >= 799 or
                    blob.y() + blob.h() >= 479):
                label = 'Move shape fully inside the picture'
            else:
                values = measurements(blob)
                if values is not None:
                    rf, ar = values
                    if hasattr(blob, 'convexity'):
                        cv = blob.convexity()
                        # Provisional gates; RF varies with cross rotation.
                        # CV=1 frames are rejected even if they resemble a cross.
                        accepted = 0.30 <= rf <= 0.85 and ar >= 0.75 and cv < 0.97
                        verdict = 'CROSS?' if accepted else 'REJECT'
                        label = '%s RF %.3f AR %.3f CV %.3f' % (verdict, rf, ar, cv)
                    else:
                        label = 'RF %.3f AR %.3f CV unavailable' % (rf, ar)
            frame.draw_rectangle(blob.x(), blob.y(), blob.w(), blob.h(),
                                 color=(255, 0, 0), thickness=3)
        frame.draw_rectangle(0, 0, 800, 46, color=(18, 24, 34), fill=True)
        frame.draw_string_advanced(10, 9, 24, 'GREEN TEST - one shape at a time',
                                   color=(255, 255, 255))
        frame.draw_rectangle(0, 430, 800, 50, color=(18, 24, 34), fill=True)
        frame.draw_string_advanced(10, 442, 24, label, color=(255, 255, 255))
        now = time.ticks_ms()
        if time.ticks_diff(now, last_print) >= 1000:
            print(label)
            last_print = now
        Display.show_image(frame)
        time.sleep_ms(30)
except KeyboardInterrupt:
    print('Green shape check stopped')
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

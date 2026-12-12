"""Run from CanMV IDE to measure solid red shapes; does not save photos."""
import os
import time
import json
from media.sensor import Sensor
from media.display import Display
from media.media import MediaManager

WIDTH = 800
HEIGHT = 480
threshold = (20, 100, 20, 127, 0, 127)
pixels_threshold = 300
area_threshold = 300
try:
    with open('/sdcard/camera_config.json', 'r') as source:
        config = json.load(source)
    threshold = tuple(config['thresholds']['RED'])
    pixels_threshold = config['pixels_threshold']
    area_threshold = config['area_threshold']
    print('Using RED threshold from camera_config.json')
except (OSError, ValueError, KeyError, TypeError) as error:
    print('Using default RED threshold:', error)


def measurements(blob):
    corners = blob.min_corners()
    twice_area = 0
    for i in range(4):
        x1, y1 = corners[i]
        x2, y2 = corners[(i + 1) % 4]
        twice_area += x1 * y2 - x2 * y1
    box_area = abs(twice_area) / 2
    side_a = ((corners[1][0] - corners[0][0]) ** 2 +
              (corners[1][1] - corners[0][1]) ** 2) ** 0.5
    side_b = ((corners[2][0] - corners[1][0]) ** 2 +
              (corners[2][1] - corners[1][1]) ** 2) ** 0.5
    cx, cy, radius = blob.enclosing_circle()
    if box_area <= 0 or radius <= 0 or max(side_a, side_b) <= 0:
        return None
    circle_fill = blob.pixels() / (3.14159265 * radius * radius)
    rectangle_fill = blob.pixels() / box_area
    aspect = min(side_a, side_b) / max(side_a, side_b)
    return circle_fill, rectangle_fill, aspect


sensor = None
display_ready = False
media_ready = False
try:
    sensor = Sensor()
    sensor.reset()
    sensor.set_pixformat(Sensor.RGB565)
    sensor.set_framesize(width=WIDTH, height=HEIGHT)
    Display.init(Display.ST7701, width=WIDTH, height=HEIGHT, to_ide=False)
    display_ready = True
    MediaManager.init()
    media_ready = True
    sensor.run()
    last_print = time.ticks_ms()
    print('RED SHAPE CHECK: show ONE solid red shape at a time.')
    while True:
        os.exitpoint()
        frame = sensor.snapshot()
        blobs = frame.find_blobs([threshold], pixels_threshold=pixels_threshold,
                                 area_threshold=area_threshold, merge=False)
        blobs = [b for b in blobs if b.w() >= 20 and b.h() >= 20]
        label = 'No red shape detected'
        if blobs:
            blob = max(blobs, key=lambda b: b.pixels())
            if (blob.x() <= 1 or blob.y() <= 1 or
                    blob.x() + blob.w() >= WIDTH - 1 or
                    blob.y() + blob.h() >= HEIGHT - 1):
                label = 'Move shape fully inside the picture'
            else:
                values = measurements(blob)
                if values is not None:
                    cf, rf, ar = values
                    # Provisional limits from the user's circle/square measurements.
                    # Validate rotated squares and other red shapes before deployment.
                    accepted = 0.70 <= rf <= 0.90 and ar >= 0.80
                    verdict = 'CIRCLE?' if accepted else 'REJECT'
                    label = '%s RF %.3f AR %.3f' % (verdict, rf, ar)
            frame.draw_rectangle(blob.x(), blob.y(), blob.w(), blob.h(),
                                 color=(255, 0, 0), thickness=3)
        # Draw overlays after measuring, so they do not affect the metrics.
        frame.draw_rectangle(0, 0, WIDTH, 46, color=(18, 24, 34), fill=True)
        frame.draw_string_advanced(10, 9, 24, 'RED TEST - one shape at a time',
                                   color=(255, 255, 255))
        frame.draw_rectangle(0, 430, WIDTH, 50, color=(18, 24, 34), fill=True)
        frame.draw_string_advanced(10, 442, 24, label, color=(255, 255, 255))
        now = time.ticks_ms()
        if time.ticks_diff(now, last_print) >= 1000:
            print(label)
            last_print = now
        Display.show_image(frame)
        time.sleep_ms(30)
except KeyboardInterrupt:
    print('Red shape check stopped')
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

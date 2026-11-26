# -*- coding: utf-8 -*-
"""把指定标题的窗口提到前台并截图（仅用于本地验证）。"""

import ctypes
import sys
import time
from ctypes import wintypes

from PIL import ImageGrab

user32 = ctypes.windll.user32
EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

keyword = sys.argv[1] if len(sys.argv) > 1 else "创作台"
output = sys.argv[2] if len(sys.argv) > 2 else "shot.png"

targets = []


def callback(hwnd, _lparam):
    length = user32.GetWindowTextLengthW(hwnd)
    if length:
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if keyword in buffer.value:
            targets.append((hwnd, buffer.value))
    return True


user32.EnumWindows(EnumWindowsProc(callback), 0)
print("匹配窗口:", targets)

for hwnd, title in targets:
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    time.sleep(1.2)

image = ImageGrab.grab()
image.save(output)
print("saved", output, image.size)

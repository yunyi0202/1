# -*- coding: utf-8 -*-
"""按窗口标题抓取窗口内容（不依赖前台，使用 PrintWindow）。

用法：python tools/_capture_hwnd.py "创作台" assets/out.png
"""

import ctypes
import sys
from ctypes import wintypes

from PIL import Image

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

keyword = sys.argv[1] if len(sys.argv) > 1 else "创作台"
output = sys.argv[2] if len(sys.argv) > 2 else "shot.png"

targets = []


def callback(hwnd, _lparam):
    length = user32.GetWindowTextLengthW(hwnd)
    if length:
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if keyword in buffer.value and user32.IsWindowVisible(hwnd):
            targets.append((hwnd, buffer.value))
    return True


user32.EnumWindows(EnumWindowsProc(callback), 0)
print("匹配窗口:", targets)
if not targets:
    sys.exit(2)

hwnd, title = targets[0]
rect = wintypes.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(rect))
width = rect.right - rect.left
height = rect.bottom - rect.top
print("窗口尺寸:", width, height)

hwnd_dc = user32.GetWindowDC(hwnd)
mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
bitmap = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
gdi32.SelectObject(mem_dc, bitmap)

# PW_RENDERFULLCONTENT = 2
ok = user32.PrintWindow(hwnd, mem_dc, 2)

buffer = ctypes.create_string_buffer(width * height * 4)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


header = BITMAPINFOHEADER()
header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
header.biWidth = width
header.biHeight = -height
header.biPlanes = 1
header.biBitCount = 32
header.biCompression = 0

gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0)
image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1)
image.convert("RGB").save(output)

gdi32.DeleteObject(bitmap)
gdi32.DeleteDC(mem_dc)
user32.ReleaseDC(hwnd, hwnd_dc)
print("PrintWindow =", ok, "saved", output)

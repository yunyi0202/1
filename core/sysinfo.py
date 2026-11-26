# -*- coding: utf-8 -*-
"""轻量系统信息：内存余量查询。

用于在拉起大模型 / ComfyUI 之前提醒用户，避免把系统内存打爆。
"""

import ctypes
from ctypes import wintypes


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memory_mb():
    """返回 (总内存MB, 可用内存MB)；非 Windows 或无权限时返回 (None, None)"""
    try:
        status = _MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None, None
        return status.ullTotalPhys // (1024 * 1024), status.ullAvailPhys // (1024 * 1024)
    except Exception:
        return None, None


def available_mb():
    return memory_mb()[1]


def describe():
    total, avail = memory_mb()
    if total is None:
        return "内存信息不可用"
    used = total - avail
    return f"内存 {used}/{total} MB（可用 {avail} MB）"


def trim_working_set(process_name="llama-server.exe"):
    """把进程的工作集刷回磁盘缓存，立刻释放物理内存。

    llama.cpp 用 mmap 加载模型，加载完会有 1-2GB 文件页留在工作集里；
    这些页随时可重新读回，EmptyWorkingSet 之后系统就不再把它们算作占用。
    返回实际释放的 MB（拿不到权限时返回 0）。
    """
    kernel32 = ctypes.windll.kernel32
    try:
        out = __import__("subprocess").run(
            ["tasklist", "/FI", f"IMAGENAME eq {process_name}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="ignore",
        ).stdout
    except Exception:
        return 0

    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split(",")]
        if len(parts) >= 2 and parts[1].isdigit():
            pids.append(int(parts[1]))
    if not pids:
        return 0

    PROCESS_SET_QUOTA = 0x0100
    PROCESS_QUERY_INFORMATION = 0x0400
    before = available_mb()
    for pid in pids:
        handle = kernel32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid
        )
        if not handle:
            continue
        try:
            ctypes.windll.psapi.EmptyWorkingSet(handle)
        finally:
            kernel32.CloseHandle(handle)
    after = available_mb()
    if before is None or after is None:
        return 0
    return max(0, after - before)


#!/usr/bin/env python3
"""支持 Range 断点续传 + 退避重试的下载器（应对代理 502）。

用法：
    python tools/download_resume.py <url> <输出路径> [期望总字节数]

每次请求一小段（默认 4MB），失败就退避重试，已下载的段保留。
"""

import os
import sys
import time
import urllib.request

CHUNK = 4 * 1024 * 1024
UA = {"User-Agent": "Mozilla/5.0"}


def probe_total(url):
    """用 Range 请求探测总长度：返回 Content-Range 里的总字节数"""
    req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            header = response.headers.get("Content-Range", "")
            if "/" in header:
                return int(header.rsplit("/", 1)[1])
            length = response.headers.get("Content-Length")
            return int(length) if length else None
    except Exception:
        return None


def fetch_range(url, start, end):
    req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={start}-{end}"})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()


def main():
    if len(sys.argv) < 3:
        print("用法: download_resume.py <url> <输出路径> [总字节数]")
        return 1
    url, dest = sys.argv[1], sys.argv[2]
    total = int(sys.argv[3]) if len(sys.argv) > 3 else None
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    part = dest + ".part"

    if total is None:
        total = probe_total(url)
        print(f"总大小：{total/1048576:.1f} MB" if total else "无法探测总大小（单流下载）", flush=True)

    existing = os.path.getsize(part) if os.path.exists(part) else 0
    print(f"已下载 {existing/1048576:.1f} MB，继续…", flush=True)

    position = existing
    failures = 0
    while total is None or position < total:
        end = position + CHUNK - 1
        if total is not None:
            end = min(end, total - 1)
        try:
            data = fetch_range(url, position, end)
            if not data:
                raise IOError("空响应")
            with open(part, "ab") as handle:
                handle.write(data)
            position += len(data)
            failures = 0
            print(f"  {position/1048576:.1f} / {total/1048576:.1f} MB" if total
                  else f"  {position/1048576:.1f} MB", flush=True)
        except Exception as exc:
            failures += 1
            if failures > 20:
                print(f"[失败] 连续 {failures} 次出错：{exc}", flush=True)
                return 1
            delay = min(2 ** failures, 20)
            print(f"  重试 {failures}（等 {delay}s）: {str(exc)[:60]}", flush=True)
            time.sleep(delay)

    os.replace(part, dest)
    print(f"✅ {dest}  {os.path.getsize(dest)/1048576:.1f} MB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

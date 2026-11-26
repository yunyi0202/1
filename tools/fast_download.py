# -*- coding: utf-8 -*-
"""多线程分块下载器（单连接慢时使用）。

用法：python tools/fast_download.py <URL> <输出路径> [连接数] [总大小] [SHA256]
支持断点续传：已存在的文件会从现有大小继续下载；分块文件按起始偏移命名，避免错位。
"""

import hashlib
import os
import shutil
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

CHUNK = 16 * 1024 * 1024


def get_total_size(url):
    request = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(request, timeout=30) as response:
        length = response.headers.get("Content-Length")
        if not length:
            raise RuntimeError("服务器未返回 Content-Length")
        return int(length)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(16 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download_range(url, start, end, part_path, retries=6):
    expected = end - start + 1
    if os.path.exists(part_path) and os.path.getsize(part_path) == expected:
        return part_path
    for attempt in range(retries):
        try:
            request = urllib.request.Request(url)
            request.add_header("Range", f"bytes={start}-{end}")
            with urllib.request.urlopen(request, timeout=180) as response:
                data = response.read()
            if len(data) != expected:
                raise RuntimeError(f"分块大小不符：{len(data)} != {expected}")
            with open(part_path, "wb") as handle:
                handle.write(data)
            return part_path
        except Exception as exc:
            if attempt == retries - 1:
                raise
            print(f"  分块 {start}-{end} 第 {attempt + 1} 次失败：{exc}，重试...")
            time.sleep(2)


def main():
    if len(sys.argv) < 3:
        raise SystemExit("用法：python tools/fast_download.py <URL> <输出路径> [连接数] [总大小] [SHA256]")

    url = sys.argv[1]
    output = os.path.abspath(sys.argv[2])
    connections = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    total = int(sys.argv[4]) if len(sys.argv) > 4 else get_total_size(url)
    expected_hash = sys.argv[5].lower() if len(sys.argv) > 5 else ""

    os.makedirs(os.path.dirname(output), exist_ok=True)
    existing = os.path.getsize(output) if os.path.exists(output) else 0
    if existing >= total:
        if expected_hash and sha256_of(output) != expected_hash:
            raise RuntimeError("现有文件大小正确但 SHA256 不匹配，请删除后重新下载：" + output)
        print(f"文件已完整：{output} ({total} bytes)")
        return

    start_offset = existing
    remainder = total - start_offset
    parts_dir = output + ".parts"
    os.makedirs(parts_dir, exist_ok=True)

    ranges = []
    position = start_offset
    while position < total:
        end = min(position + CHUNK - 1, total - 1)
        ranges.append((position, end))
        position = end + 1

    print(f"文件总大小 {total / 1024 / 1024:.1f} MB，已有 {existing / 1024 / 1024:.1f} MB，"
          f"剩余 {remainder / 1024 / 1024:.1f} MB，分 {len(ranges)} 块用 {connections} 线程下载")

    with ThreadPoolExecutor(max_workers=connections) as executor:
        futures = {}
        for begin, end in ranges:
            part = os.path.join(parts_dir, f"part-{begin:012d}")
            futures[executor.submit(download_range, url, begin, end, part)] = (begin, end)
        for future in as_completed(futures):
            begin, end = futures[future]
            future.result()
            print(f"  分块 {begin}-{end} 完成")

    mode = "ab" if existing else "wb"
    with open(output, mode) as target:
        for begin, end in ranges:
            part = os.path.join(parts_dir, f"part-{begin:012d}")
            with open(part, "rb") as source:
                while True:
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    target.write(block)

    final_size = os.path.getsize(output)
    if final_size != total:
        raise RuntimeError(f"下载后大小不符：{final_size} != {total}")

    if expected_hash:
        actual_hash = sha256_of(output)
        print(f"SHA256: {actual_hash}")
        if actual_hash != expected_hash:
            raise RuntimeError(f"SHA256 不匹配，期望 {expected_hash}，请删除 {output} 后重试")
        print("✅ SHA256 校验通过")

    shutil.rmtree(parts_dir, ignore_errors=True)
    print(f"✅ 下载完成：{output} ({final_size} bytes)")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)

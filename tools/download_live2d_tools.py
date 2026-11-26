#!/usr/bin/env python3
"""下载 Live2D 建模所需工具：Cubism Editor 安装包 + Mark 分层 PSD 参考。

    python tools/download_live2d_tools.py

下载到 tools/_live2d_tools/（体积较大，默认已加入 .gitignore）。
Cubism Editor 免费版可导出 .moc3，限制：1 张 2048 贴图 / 100 ArtMesh /
30 参数 / 50 Deformer / 30 Part，对简单 Q 版桌宠足够。
许可证：Live2D Editor Software License Agreement
        https://www.live2d.com/eula/live2D-editor-software-license-agreement_en.html
"""

import hashlib
import os
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE_DIR, "tools", "_live2d_tools")
UA = {"User-Agent": "Mozilla/5.0"}

# 默认只下小文件。Editor 安装包 236MB，服务器不支持 Range 且国内线路约 100KB/s，
# 用 --editor 显式开启（建议改用浏览器下载，见 下载说明.txt）。
FILES = [
    ("mark_free_Import.psd",
     "https://cubism.live2d.com/sample-data/bin/mark_psd/mark_free_Import.psd"),
]
EDITOR_FILE = ("Live2D_Cubism_Setup_5.3.05.exe",
               "https://cubism.live2d.com/editor/bin/Live2D_Cubism_Setup_5.3.05.exe")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    targets = list(FILES)
    if "--editor" in sys.argv:
        targets.append(EDITOR_FILE)
    else:
        print("提示：Cubism Editor 安装包（236MB）默认不下载。")
        print("      需要时加 --editor，或用浏览器下载（更快且支持断点，见 下载说明.txt）")
    for name, url in targets:
        dest = os.path.join(OUT_DIR, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            print(f"跳过（已存在）：{name}  {os.path.getsize(dest)/1048576:.1f} MB")
            continue
        print(f"下载 {name} …", flush=True)
        tmp = dest + ".part"
        for attempt in range(4):
            try:
                request = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(request, timeout=60) as response:
                    total = int(response.headers.get("Content-Length") or 0)
                    done = 0
                    with open(tmp, "wb") as handle:
                        while True:
                            block = response.read(1 << 20)
                            if not block:
                                break
                            handle.write(block)
                            done += len(block)
                            if total and done % (8 << 20) < (1 << 20):
                                print(f"  {done/1048576:.0f}/{total/1048576:.0f} MB", flush=True)
                if total and os.path.getsize(tmp) != total:
                    raise IOError(f"大小不符 {os.path.getsize(tmp)} != {total}")
                os.replace(tmp, dest)
                print(f"✅ {name}  {os.path.getsize(dest)/1048576:.1f} MB  SHA256={sha256(dest)[:16]}…")
                break
            except Exception as exc:
                print(f"  重试 {attempt+1}: {str(exc)[:70]}", flush=True)
                time.sleep(2 * (attempt + 1))
        else:
            print(f"[失败] {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

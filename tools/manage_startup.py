# -*- coding: utf-8 -*-
"""开机自启项管理：先看清楚，再决定关谁。所有改动都可回滚。

用法：
    python tools/manage_startup.py                 # 只扫描，列出所有自启项
    python tools/manage_startup.py --disable KuGou8 TapTap
    python tools/manage_startup.py --enable KuGou8
    python tools/manage_startup.py --backups       # 查看做过哪些改动

原则：
- 只动 HKCU（当前用户），不需要管理员权限；HKLM 项只报告不建议
- 每次改动前把原值写到 logs/startup_backup_*.json，随时可还原
- 绝不碰系统组件（SecurityHealth 等）和当前正在用的工具
"""

import json
import os
import subprocess
import sys
import time
import winreg

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_DIR = os.path.join(BASE_DIR, "logs")

RUN_PATHS = [
    ("HKCU", winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ("HKCU", winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
]

# 建议关闭：纯启动器/更新器，开机后按需手动打开即可
RECOMMEND_OFF = {
    "Steam": "游戏平台，开着就是后台常驻 + webhelper",
    "KuGou8": "酷狗音乐，听歌时再开",
    "TapTap": "游戏平台启动器",
    "electron.app.学习通": "学习通，上课再用",
    "MicrosoftEdgeAutoLaunch_3F90F5C9715B5BBC4A4737CE0F909456": "Edge 开机自动拉起",
    "TX Mascot": "腾讯游戏桌面挂件",
}

# 绝对不能动的
PROTECTED = {"SecurityHealth"}


def read_entries():
    entries = []
    for scope, root, path in RUN_PATHS:
        try:
            key = winreg.OpenKey(root, path, 0, winreg.KEY_READ)
        except OSError:
            continue
        index = 0
        while True:
            try:
                name, value, _kind = winreg.EnumValue(key, index)
            except OSError:
                break
            entries.append({"name": name, "command": value, "scope": scope,
                            "path": path, "writable": scope == "HKCU"})
            index += 1
        winreg.CloseKey(key)
    return entries


def running_memory():
    """进程名 -> 合并内存MB，用来看某条自启项现在占多少"""
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="ignore", timeout=20,
        ).stdout
    except Exception:
        return {}
    result = {}
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split(",")]
        if len(parts) < 5:
            continue
        name = parts[0]
        mem = parts[4].replace(" K", "").replace(",", "").strip()
        if not mem.isdigit():
            continue
        key = os.path.splitext(name)[0].lower()
        result[key] = result.get(key, 0) + int(mem) // 1024
    return result


def backup(entries):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(BACKUP_DIR, f"startup_backup_{stamp}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(entries, handle, ensure_ascii=False, indent=2)
    return path


def disable(names):
    targets = [e for e in read_entries() if e["name"] in names]
    if not targets:
        print("没有匹配的自启项")
        return 1
    blocked = [e["name"] for e in targets if not e["writable"] or e["name"] in PROTECTED]
    doable = [e for e in targets if e["writable"] and e["name"] not in PROTECTED]

    if blocked:
        print("跳过（需要管理员权限或受保护）：" + "、".join(blocked))
    if not doable:
        return 1

    path = backup(doable)
    print(f"已备份原值：{path}")
    for entry in doable:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, entry["path"], 0, winreg.KEY_ALL_ACCESS)
        try:
            winreg.DeleteValue(key, entry["name"])
            print(f"  已禁用：{entry['name']}")
        except OSError as exc:
            print(f"  取消失败：{entry['name']}（{exc}）")
        finally:
            winreg.CloseKey(key)

    # 故意不去结束已经运行的进程：用户可能正在用（比如浏览器），
    # 禁用只影响下次开机，当前会话里的实例照常工作。
    return 0


def enable(names):
    files = sorted(
        (f for f in os.listdir(BACKUP_DIR) if f.startswith("startup_backup_")),
        reverse=True,
    ) if os.path.isdir(BACKUP_DIR) else []
    if not files:
        print("没有备份可以还原")
        return 1
    restored = 0
    for filename in files:
        path = os.path.join(BACKUP_DIR, filename)
        with open(path, "r", encoding="utf-8") as handle:
            entries = json.load(handle)
        remaining = []
        for entry in entries:
            if entry["name"] in names:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, entry["path"], 0, winreg.KEY_ALL_ACCESS)
                try:
                    winreg.SetValueEx(key, entry["name"], 0, winreg.REG_SZ, entry["command"])
                    print(f"  已恢复：{entry['name']}")
                    restored += 1
                except OSError as exc:
                    print(f"  恢复失败：{entry['name']}（{exc}）")
                    remaining.append(entry)
                finally:
                    winreg.CloseKey(key)
            else:
                remaining.append(entry)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(remaining, handle, ensure_ascii=False, indent=2)
    return 0 if restored else 1


def show():
    entries = read_entries()
    mem = running_memory()
    print(f"{'自启项':<52}{'来源':<8}{'当前占用':<10}建议")
    print("-" * 92)
    for entry in entries:
        exe = os.path.basename(entry["command"].strip('"').split('"')[0]).lower()
        stem = os.path.splitext(exe)[0]
        used = mem.get(stem, 0)
        hint = RECOMMEND_OFF.get(entry["name"], "")
        if entry["name"] in PROTECTED:
            hint = "系统组件，别动"
        elif entry["name"].startswith("WorkBuddy"):
            hint = "当前正在用的工具"
        print(f"{entry['name'][:50]:<52}{entry['scope']:<8}"
              f"{(str(used) + ' MB') if used else '-':<10}{hint}")
    print("-" * 92)
    print("说明：HKLM 项需要管理员权限才能禁用；HKCU 项可直接关。")
    print("关闭：python tools/manage_startup.py --disable <名字…>")
    print("恢复：python tools/manage_startup.py --enable <名字…>")
    return 0


def main():
    args = sys.argv[1:]
    if "--disable" in args:
        index = args.index("--disable")
        return disable(args[index + 1:])
    if "--enable" in args:
        index = args.index("--enable")
        return enable(args[index + 1:])
    if "--backups" in args:
        files = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("startup_backup_")) \
            if os.path.isdir(BACKUP_DIR) else []
        print("备份文件：" + ("、".join(files) if files else "无"))
        return 0
    return show()


if __name__ == "__main__":
    sys.exit(main())

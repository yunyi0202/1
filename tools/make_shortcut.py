# -*- coding: utf-8 -*-
"""生成桌面快捷方式（名字、图标全部来自角色配置，不写死任何角色）。

用法：
    python tools/make_shortcut.py              # 创作台 + 当前角色
    python tools/make_shortcut.py --panel      # 只生成创作台
    python tools/make_shortcut.py --pet        # 只生成当前角色的桌宠
    python tools/make_shortcut.py --all        # 角色库里每个角色各生成一个桌宠
    python tools/make_shortcut.py --list       # 只看桌面上有哪些本项目的快捷方式
    python tools/make_shortcut.py --remove     # 删除本项目生成的快捷方式

要点：
1. `.lnk` 必须用 `pylnk3.for_file()` 生成，它会写入完整的 shell item ID 列表；
   只写 LinkInfo 的快捷方式双击时会被系统拒绝（“没有应用程序与此操作的指定文件有关联”）。
2. 生成后要通知资源管理器刷新图标缓存，否则桌面上会出现“建好了但看不见”。
3. 桌面目录不写死 `~/Desktop`：OneDrive 或组策略重定向后，真实桌面可能在别处。
"""

import os
import shutil
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.character_store import active_id, list_characters  # noqa: E402
from core.oc_profile import find_icon, find_sprite, load_config, pet_title, slug  # noqa: E402

ICON_SIZES = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
PANEL_TITLE = "桌宠创作台"
CSIDL_DESKTOPDIRECTORY = 0x0010


def desktop_dir():
    """真实桌面路径（兼容 OneDrive 重定向、企业组策略）"""
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(
            None, CSIDL_DESKTOPDIRECTORY, None, 0, buffer
        )
        if buffer.value and os.path.isdir(buffer.value):
            return buffer.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def refresh_desktop():
    """通知资源管理器刷新，否则新建的图标可能半天不出现（看起来像没创建成功）"""
    try:
        import ctypes

        shell32 = ctypes.windll.shell32
        SHCNE_UPDATEDIR = 0x00001000
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_PATHW = 0x0005
        SHCNF_FLUSH = 0x1000
        shell32.SHChangeNotify(
            SHCNE_UPDATEDIR,
            SHCNF_PATHW | SHCNF_FLUSH,
            ctypes.c_wchar_p(desktop_dir()),
            None,
        )
        shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_FLUSH, None, None)
        return True
    except Exception:
        return False


def pythonw_path():
    """优先 pythonw（不弹黑窗）；找不到就退回 python"""
    for name in ("pythonw", "python"):
        path = shutil.which(name)
        if path and os.path.exists(path):
            return path
    # which 失败时用当前解释器同目录的 pythonw
    candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if os.path.exists(candidate):
        return candidate
    return sys.executable


def make_icon(oc, sprite_path):
    """角色图标：配置里指定了就复用，否则用立绘现场生成一个 .ico"""
    icon_path = find_icon(oc)
    if icon_path and os.path.exists(icon_path):
        return icon_path
    if not sprite_path:
        return None

    from PIL import Image

    target = os.path.join(BASE_DIR, "assets", f"{slug(oc)}.ico")
    source = Image.open(sprite_path).convert("RGBA")
    canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    scale = min(240 / source.width, 240 / source.height)
    resized = source.resize(
        (max(1, int(source.width * scale)), max(1, int(source.height * scale))),
        Image.LANCZOS,
    )
    canvas.paste(
        resized, ((256 - resized.width) // 2, (256 - resized.height) // 2), resized
    )
    canvas.save(target, format="ICO", sizes=ICON_SIZES)
    return target


def _write_link(title, script, arguments, icon_path, description):
    """写一个快捷方式，并读回校验（目标 / IDList），写坏了立刻能发现"""
    from pylnk3 import Lnk, WINDOW_NORMAL, for_file

    target = pythonw_path()
    if not os.path.exists(target):
        raise FileNotFoundError(
            f"找不到 Python 解释器：{target}\n"
            "  如果 WorkBuddy 重装过，请重新运行 python tools/make_shortcut.py"
        )

    link = os.path.join(desktop_dir(), f"{title}.lnk")
    if os.path.exists(link):
        os.remove(link)

    for_file(
        target,
        lnk_name=link,
        arguments=arguments or f'"{os.path.join(BASE_DIR, script)}"',
        description=description,
        icon_file=icon_path or "",
        icon_index=0,
        work_dir=BASE_DIR,
        window_mode=WINDOW_NORMAL,
    )

    saved = Lnk(link)
    ids = len(saved.shell_item_id_list.items) if saved.shell_item_id_list else 0
    if ids == 0:
        raise RuntimeError(f"{link} 缺少 shell item ID 列表，双击会没反应，请重试")
    if os.path.normcase(saved.path or "") != os.path.normcase(target):
        raise RuntimeError(f"{link} 的目标写错了：{saved.path}")
    return link


def create_panel_shortcut(icon_path):
    return _write_link(
        PANEL_TITLE,
        "creator_panel.py",
        None,
        icon_path,
        "创建、管理桌宠，并把它们放到桌面上",
    )


def create_pet_shortcut(oc, char_id, icon_path):
    script = os.path.join(BASE_DIR, "desktop_pet.py")
    return _write_link(
        pet_title(oc),
        "desktop_pet.py",
        f'"{script}" --character "{char_id}"',
        icon_path,
        f"{oc.get('name') or 'OC'} 桌面桌宠",
    )


def list_shortcuts():
    """列出桌面上属于本项目的快捷方式"""
    from pylnk3 import Lnk

    folder = desktop_dir()
    found = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".lnk"):
            continue
        path = os.path.join(folder, name)
        try:
            link = Lnk(path)
        except Exception:
            continue
        args = (link.arguments or "").lower()
        work_dir = (link.work_dir or "").lower()
        root = BASE_DIR.lower()
        if root in args or root in work_dir:
            found.append((name, link.path, link.arguments))
    return found


def main():
    folder = desktop_dir()

    if "--list" in sys.argv:
        items = list_shortcuts()
        if not items:
            print(f"桌面（{folder}）上没有本项目的快捷方式")
            return 0
        print(f"桌面：{folder}")
        for name, target, args in items:
            print(f"  {name}")
            print(f"    目标：{target}")
            print(f"    参数：{args}")
        return 0

    if "--remove" in sys.argv:
        removed = []
        for name, _target, _args in list_shortcuts():
            os.remove(os.path.join(folder, name))
            removed.append(name[:-4])
        print("已删除：" + ("、".join(removed) if removed else "桌面上没有相关快捷方式"))
        refresh_desktop()
        return 0

    if "--all" in sys.argv:
        characters = list_characters()
        if not characters:
            print("角色库是空的，先打开创作台建一个角色")
            return 1
        print(f"桌面：{folder}")
        for item in characters:
            oc = dict(item["config"])
            oc.setdefault("name", item["name"])
            icon = make_icon(oc, item["sprite"])
            if not item["has_sprite"]:
                print(f"⚠️  {item['name']} 还没有透明立绘，桌宠快捷方式启动会失败")
            link = create_pet_shortcut(oc, item["id"], icon)
            print(f"✅ {os.path.basename(link)}")
        print("   桌面已刷新" if refresh_desktop() else "   桌面刷新失败，按 F5 刷新桌面")
        return 0

    oc = load_config() or {}
    char_id = active_id() or slug(oc)
    sprite_path = find_sprite(oc)
    icon_path = make_icon(oc, sprite_path)

    want_panel = "--pet" not in sys.argv
    want_pet = "--panel" not in sys.argv

    if want_pet and not sprite_path:
        print("⚠️  当前角色没有透明立绘，桌宠快捷方式启动会失败（创作台可以正常打开）")

    print(f"桌面：{folder}")
    try:
        if want_panel:
            print(f"✅ 创作台：{create_panel_shortcut(icon_path)}")
        if want_pet:
            print(f"✅ 桌宠：{create_pet_shortcut(oc, char_id, icon_path)}")
    except Exception as exc:  # noqa: BLE001
        print(f"❌ 创建失败：{exc}")
        return 1

    print(f"   目标解释器：{pythonw_path()}")
    print(
        "   桌面已刷新"
        if refresh_desktop()
        else "   桌面刷新失败，按 F5 刷新桌面即可看到图标"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

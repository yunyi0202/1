# -*- coding: utf-8 -*-
"""角色库：一个项目里可以存放多个 OC，各自独立的配置与立绘。

目录结构：
    assets/characters/<角色id>/oc_config.json
    assets/characters/<角色id>/sprite.png
    assets/active_character.json     {"id": "..."}

兼容旧版：assets/oc_config.json 视为默认角色，第一次访问时自动迁入角色库。
"""

import json
import os
import re
import shutil
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
CHAR_ROOT = os.path.join(ASSETS_DIR, "characters")
ACTIVE_PATH = os.path.join(ASSETS_DIR, "active_character.json")
LEGACY_CONFIG = os.path.join(ASSETS_DIR, "oc_config.json")

DEFAULT_ID = "default"


def slug_for(name):
    """名字 → 可做目录名的 id（保留中文）"""
    return _slug(name)


def _slug(name):
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", (name or "").strip()).strip("_")
    return cleaned or DEFAULT_ID


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def char_dir(char_id):
    return os.path.join(CHAR_ROOT, char_id)


def config_path(char_id):
    return os.path.join(char_dir(char_id), "oc_config.json")


def sprite_path(char_id):
    return os.path.join(char_dir(char_id), "sprite.png")


# ---------------------------------------------------------------- 旧版迁移

def ensure_seed():
    """把旧的单角色配置迁进角色库，保证老用户升级后角色还在"""
    os.makedirs(CHAR_ROOT, exist_ok=True)
    if list_ids():
        return
    legacy = _read_json(LEGACY_CONFIG)
    if not legacy:
        return
    char_id = _slug(legacy.get("name"))
    target_dir = char_dir(char_id)
    os.makedirs(target_dir, exist_ok=True)
    shutil.copy2(LEGACY_CONFIG, config_path(char_id))

    # 立绘搬进角色自己的目录，之后换角色互不影响
    old_sprite = legacy.get("sprite")
    if old_sprite:
        source = old_sprite if os.path.isabs(old_sprite) else os.path.join(BASE_DIR, old_sprite)
        if os.path.exists(source):
            shutil.copy2(source, sprite_path(char_id))
            legacy["sprite"] = os.path.relpath(sprite_path(char_id), BASE_DIR)
            _write_json(config_path(char_id), legacy)
    set_active(char_id)


# ---------------------------------------------------------------- 读取

def list_ids():
    if not os.path.isdir(CHAR_ROOT):
        return []
    return sorted(
        name for name in os.listdir(CHAR_ROOT)
        if os.path.isfile(config_path(name))
    )


def load_raw(char_id):
    return _read_json(config_path(char_id))


def list_characters():
    """给面板用：每个角色的 id / 名字 / 配置 / 立绘 / 是否有图"""
    ensure_seed()
    items = []
    for char_id in list_ids():
        config = load_raw(char_id) or {}
        sprite = first_existing_sprite(char_id, config)
        items.append(
            {
                "id": char_id,
                "name": config.get("name") or char_id,
                "config": config,
                "sprite": sprite,
                "has_sprite": bool(sprite),
                "updated": os.path.getmtime(config_path(char_id)),
            }
        )
    items.sort(key=lambda item: (-item["updated"], item["name"]))
    return items


def first_existing_sprite(char_id, config=None):
    config = config if config is not None else (load_raw(char_id) or {})
    candidates = [sprite_path(char_id)]
    if config.get("sprite"):
        candidates.append(
            config["sprite"] if os.path.isabs(config["sprite"])
            else os.path.join(BASE_DIR, config["sprite"])
        )
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def active_id():
    ensure_seed()
    data = _read_json(ACTIVE_PATH) or {}
    chosen = data.get("id")
    if chosen and os.path.isfile(config_path(chosen)):
        return chosen
    ids = list_ids()
    return ids[0] if ids else None


def set_active(char_id):
    _write_json(ACTIVE_PATH, {"id": char_id, "at": time.time()})


def active_character():
    char_id = active_id()
    if not char_id:
        return None
    return load_raw(char_id)


# ---------------------------------------------------------------- 写入

def save_character(char_id, config, sprite_source=None, make_active=True):
    """保存角色；sprite_source 给了就把图片复制进角色目录"""
    os.makedirs(char_dir(char_id), exist_ok=True)
    if sprite_source and os.path.exists(sprite_source):
        shutil.copy2(sprite_source, sprite_path(char_id))
        config["sprite"] = os.path.relpath(sprite_path(char_id), BASE_DIR)
    _write_json(config_path(char_id), config)

    if make_active:
        set_active(char_id)
    return char_id


def delete_character(char_id):
    folder = char_dir(char_id)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    if active_id() == char_id:
        ids = list_ids()
        if ids:
            set_active(ids[0])
        elif os.path.exists(ACTIVE_PATH):
            os.remove(ACTIVE_PATH)

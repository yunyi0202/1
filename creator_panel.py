# -*- coding: utf-8 -*-
"""桌宠创作台：管理多个 OC，填人设、配立绘，一键把某个角色放到桌面上。

- 左侧列出所有角色，可直接选一个启动
- 右侧编辑人设，保存后自动生成角色 Prompt
- 支持「选择图片 → 白底转透明」的简化流程
"""

import faulthandler
import logging
import hashlib
import os
import shutil
import subprocess
import sys
import time
import traceback

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from PyQt6.QtCore import Qt, QSize, QThread, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QProgressDialog,
    QAbstractScrollArea,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core import character_store, sysinfo
from core.oc_profile import ART_STYLES, SPECIES_KINDS, save_prompt_files
from memory.chat_memory import set_memory_file

# 字段顺序：key -> (标签, 是否多行, 占位提示)
FIELDS = [
    ("name", "名字", False, "例：凨逸"),
    ("species", "种族 / 来历", False, "例：风云狼，带星月狼血脉"),
    ("age", "年龄", False, "例：相当于人类 18-20 岁"),
    ("personality", "性格", True, "阳光开朗、精力旺盛；遇到正事会立刻收心"),
    ("appearance", "外貌", True, "毛色、花纹、眼睛、体型、特殊标记（会写进立绘提示词）"),
    ("background", "背景与能力", True, "住在哪、有什么能力"),
    ("likes", "喜欢", False, "多个用逗号分隔"),
    ("dislikes", "讨厌", False, "多个用逗号分隔"),
    ("dream", "梦想", False, "想做的事"),
    ("speech_style", "说话风格", True, "语气词、语速、口头禅"),
    ("user_call", "TA 怎么称呼你", False, "默认：你"),
    ("relationship", "和你的关系", False, "朋友 / 伴侣 / 搭档……"),
    ("greeting", "开场白", True, "第一次见面时说的话"),
]

MULTILINE_KEYS = {key for key, _, multi, _ in FIELDS if multi}


def _same_image(path_a, path_b):
    """两张图内容是否一致（换图判断用；比读像素便宜，比只看大小可靠）"""
    try:
        if os.path.getsize(path_a) != os.path.getsize(path_b):
            return False
        digests = []
        for path in (path_a, path_b):
            sha = hashlib.sha1()
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    sha.update(chunk)
            digests.append(sha.hexdigest())
        return digests[0] == digests[1]
    except OSError:
        return False


class ExpressionRebuildWorker(QThread):
    """按当前立绘重新定位五官 + 重画表情贴图。

    两步是必须连着做的：make_face_rig 测眼睛位置写 face.json，
    make_expressions 再用它算嘴、眉、腮红和符号的坐标。
    """

    done = pyqtSignal(bool, str)

    def __init__(self, char_id, parent=None):
        super().__init__(parent)
        self.char_id = char_id

    def _run_script(self, name):
        script = os.path.join(BASE_DIR, "tools", name)
        result = subprocess.run(
            [sys.executable, script, "--character", self.char_id],
            capture_output=True, text=True, timeout=600, cwd=BASE_DIR,
            errors="replace",
        )
        return result.returncode == 0, (result.stdout or "") + (result.stderr or "")

    def _backup(self):
        """先把旧的表情与五官参数挪一份：重画中途失败还能拿回来"""
        folder = character_store.char_dir(self.char_id)
        backup = os.path.join(folder, "_face_prev")
        try:
            if os.path.isdir(backup):
                shutil.rmtree(backup)
            os.makedirs(backup, exist_ok=True)
            for name in ("face", "expressions"):
                source = os.path.join(folder, name)
                if os.path.isdir(source):
                    shutil.copytree(source, os.path.join(backup, name))
        except OSError:
            pass

    def run(self):
        self._backup()
        ok, output = self._run_script("make_face_rig.py")
        if not ok:
            self.done.emit(False, "定位五官失败：\n" + output[-600:])
            return
        ok, output = self._run_script("make_expressions.py")
        if not ok:
            self.done.emit(False, "画表情失败：\n" + output[-600:])
            return
        self.done.emit(True, output[-200:])


class CreatorPanel(QWidget):
    def __init__(self, initial_id=None):
        super().__init__()
        self.setWindowTitle("桌宠创作台")
        self.resize(1040, 680)
        self.setStyleSheet(
            "QWidget { background: #f3f9fe; color: #1f3446;"
            " font-family: 'Microsoft YaHei UI', 'Microsoft YaHei'; font-size: 13px; }"
            "QListWidget { background: white; border: 1px solid #d8e9f7; border-radius: 10px; }"
            "QListWidget::item { padding: 6px; border-radius: 8px; }"
            "QListWidget::item:selected { background: #e2f1fd; color: #14567f; }"
            "QLineEdit, QTextEdit { background: white; border: 1px solid #cfe3f3;"
            " border-radius: 8px; padding: 6px 8px; }"
            "QLineEdit:focus, QTextEdit:focus { border: 1px solid #6fb6e8; }"
            "QLabel#hint { color: #6d8298; font-size: 12px; }"
        )

        self.current_id = None
        self.pending_sprite = None
        self._expr_worker = None
        self.pending_refs = []      # 本次新选的参考图（绝对路径）
        self.saved_refs = []        # 已存进角色目录的参考图（相对路径）
        self.fields = {}

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)
        root.addWidget(self._build_left(), 0)
        root.addWidget(self._build_right(), 1)

        self.reload_list(select_id=initial_id)

    # ------------------------------------------------------------ 左侧列表

    def _build_left(self):
        panel = QWidget()
        panel.setFixedWidth(250)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        title = QLabel("我的桌宠")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #14567f;")
        layout.addWidget(title)

        self.list_widget = QListWidget()
        self.list_widget.setIconSize(QSize(40, 40))
        self.list_widget.currentItemChanged.connect(self._on_select)
        layout.addWidget(self.list_widget, 1)

        row = QHBoxLayout()
        new_btn = QPushButton("＋ 新建")
        new_btn.setStyleSheet(
            "QPushButton { background: #4aa8e8; color: white; border: none;"
            " border-radius: 9px; padding: 8px 12px; font-weight: 600; }"
            "QPushButton:hover { background: #3897d8; }"
        )
        new_btn.clicked.connect(self.new_character)
        delete_btn = QPushButton("删除")
        delete_btn.setStyleSheet(
            "QPushButton { background: #f0f5f9; color: #7b4a4a; border: 1px solid #dbe7ef;"
            " border-radius: 9px; padding: 8px 12px; }"
            "QPushButton:hover { background: #fdeeee; }"
        )
        delete_btn.clicked.connect(self.delete_character)
        row.addWidget(new_btn, 1)
        row.addWidget(delete_btn)
        layout.addLayout(row)
        return panel

    # ------------------------------------------------------------ 右侧编辑区

    def _build_right(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(14)

        self.preview = QLabel("还没有立绘")
        self.preview.setFixedSize(170, 210)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet(
            "border: 1px dashed #b8d8ef; border-radius: 12px; color: #8aa2b6; background: white;"
        )
        preview_box = QVBoxLayout()
        preview_box.addWidget(self.preview)
        preview_box.addStretch(1)
        top.addLayout(preview_box)

        actions = QVBoxLayout()
        actions.setSpacing(8)
        self.title_label = QLabel("新建角色")
        self.title_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #14567f;")
        actions.addWidget(self.title_label)
        self.sprite_hint = QLabel("")
        self.sprite_hint.setObjectName("hint")
        self.sprite_hint.setWordWrap(True)
        self.sprite_hint.setMinimumWidth(0)
        actions.addWidget(self.sprite_hint)

        pick_btn = QPushButton("选择立绘图片…")
        pick_btn.clicked.connect(self.pick_sprite)
        cut_btn = QPushButton("把白底变成透明")
        cut_btn.clicked.connect(self.make_transparent)
        generate_btn = QPushButton("用本地模型生成（ComfyUI）")
        generate_btn.clicked.connect(self.generate_portrait)
        ref_btn = QPushButton("添加参考图…（最多 3 张）")
        ref_btn.clicked.connect(self.add_references)
        clear_ref_btn = QPushButton("清空参考图")
        clear_ref_btn.clicked.connect(self.clear_references)
        rebuild_btn = QPushButton("按当前立绘重画表情")
        rebuild_btn.clicked.connect(lambda: self.rebuild_expressions())
        for button in (pick_btn, cut_btn, ref_btn, clear_ref_btn, generate_btn, rebuild_btn):
            button.setMinimumWidth(0)
            button.setMaximumWidth(280)
            button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            actions.addWidget(button)

        self.use_ref_check = QCheckBox("生成时用参考图辅助")
        self.use_ref_check.setChecked(True)
        self.use_ref_check.setMaximumWidth(280)
        actions.addWidget(self.use_ref_check)

        self.trim_check = QCheckBox("生成图里带小头像框，抠底时裁掉")
        self.trim_check.setToolTip(
            "AI 有时会在右上角画一个原图缩略框。勾上后抠底会把这部分整块裁掉，"
            "避免桌面上多出一个迷你角色。"
        )
        self.trim_check.setMaximumWidth(280)
        actions.addWidget(self.trim_check)

        self.ref_hint = QLabel("参考图：未添加（可选）")
        self.ref_hint.setObjectName("hint")
        self.ref_hint.setWordWrap(True)
        self.ref_hint.setMinimumWidth(0)
        actions.addWidget(self.ref_hint)

        actions.addStretch(1)
        top.addLayout(actions, 1)
        layout.addLayout(top)

        form_container = QWidget()
        form_container.setMinimumWidth(0)
        self.form = QFormLayout(form_container)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        self.form.setHorizontalSpacing(12)
        self.form.setVerticalSpacing(8)
        self.style_combo = QComboBox()
        for key, label in ART_STYLES.items():
            self.style_combo.addItem(label, key)
        self.species_combo = QComboBox()
        for key, label in SPECIES_KINDS.items():
            self.species_combo.addItem(label, key)
        for combo in (self.style_combo, self.species_combo):
            combo.setMaximumWidth(280)
            combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.form.addRow("画风", self.style_combo)
        self.form.addRow("物种", self.species_combo)

        for key, label, multiline, placeholder in FIELDS:
            if multiline:
                editor = QTextEdit()
                editor.setPlaceholderText(placeholder)
                editor.setFixedHeight(62)
            else:
                editor = QLineEdit()
                editor.setPlaceholderText(placeholder)
            editor.setMinimumWidth(0)
            editor.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.fields[key] = editor
            self.form.addRow(label, editor)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(0)
        scroll.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        scroll.setWidget(form_container)
        layout.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("hint")
        bottom.addWidget(self.status, 1)

        save_btn = QPushButton("保存")
        save_btn.setStyleSheet(
            "QPushButton { background: #eaf4fb; color: #14567f; border: 1px solid #cfe3f3;"
            " border-radius: 9px; padding: 9px 18px; font-weight: 600; }"
            "QPushButton:hover { background: #ddeefb; }"
        )
        save_btn.clicked.connect(lambda: self.save(silent=False))
        launch_btn = QPushButton("放到桌面上")
        launch_btn.setStyleSheet(
            "QPushButton { background: #4aa8e8; color: white; border: none;"
            " border-radius: 9px; padding: 9px 20px; font-weight: 700; }"
            "QPushButton:hover { background: #3897d8; }"
        )
        launch_btn.clicked.connect(self.launch_pet)
        bottom.addWidget(save_btn)
        bottom.addWidget(launch_btn)
        layout.addLayout(bottom)
        return panel

    # ------------------------------------------------------------ 列表操作

    def reload_list(self, select_id=None):
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        characters = character_store.list_characters()
        active = character_store.active_id()
        for char in characters:
            label = char["name"]
            if char["id"] == active:
                label += "（当前）"
            if not char["has_sprite"]:
                label += " · 缺立绘"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, char["id"])
            if char["sprite"]:
                item.setIcon(QIcon(QPixmap(char["sprite"]).scaled(
                    40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)))
            self.list_widget.addItem(item)
        self.list_widget.blockSignals(False)

        target = select_id or active
        for index in range(self.list_widget.count()):
            if self.list_widget.item(index).data(Qt.ItemDataRole.UserRole) == target:
                self.list_widget.setCurrentRow(index)
                return
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)

    def _on_select(self, current, _previous=None):
        if current is None:
            return
        char_id = current.data(Qt.ItemDataRole.UserRole)
        self.load_character(char_id)

    def load_character(self, char_id):
        config = character_store.load_raw(char_id) or {}
        self.current_id = char_id
        self.pending_sprite = None
        for key, editor in self.fields.items():
            value = config.get(key, "")
            if isinstance(value, list):
                value = "，".join(str(v) for v in value)
            if isinstance(editor, QTextEdit):
                editor.setPlainText(str(value))
            else:
                editor.setText(str(value))
        self.title_label.setText(f"{config.get('name') or char_id}")
        self.pending_refs = []
        self.saved_refs = list(config.get("references") or [])
        if not self.saved_refs and config.get("reference"):
            self.saved_refs = [config["reference"]]
        self.use_ref_check.setChecked(config.get("use_reference") is not False)
        self._set_combo(self.style_combo, config.get("art_style") or "chibi")
        self._set_combo(self.species_combo, config.get("species_kind") or "auto")
        self._refresh_ref_hint()
        self._refresh_preview(character_store.first_existing_sprite(char_id, config))
        self.status.setText(sysinfo.describe())

    @staticmethod
    def _set_combo(combo, key):
        index = combo.findData(key)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _refresh_preview(self, sprite_path):
        if sprite_path and os.path.exists(sprite_path):
            pixmap = QPixmap(sprite_path).scaled(
                166, 206, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            self.preview.setPixmap(pixmap)
            self.preview.setStyleSheet("border-radius: 12px; background: white;")
            self.sprite_hint.setText(f"立绘：{os.path.basename(sprite_path)}")
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("还没有立绘")
            self.preview.setStyleSheet(
                "border: 1px dashed #b8d8ef; border-radius: 12px;"
                " color: #8aa2b6; background: white;"
            )
            self.sprite_hint.setText("没有透明立绘，桌宠无法启动")

    # ------------------------------------------------------------ 表单

    def _collect(self):
        config = {}
        for key, _, _, _ in FIELDS:
            editor = self.fields[key]
            value = editor.toPlainText() if isinstance(editor, QTextEdit) else editor.text()
            value = value.strip()
            if key in ("likes", "dislikes"):
                parts = [p.strip() for p in value.replace("，", ",").split(",") if p.strip()]
                config[key] = parts
            else:
                config[key] = value
        config["art_style"] = self.style_combo.currentData() or "chibi"
        config["species_kind"] = self.species_combo.currentData() or "auto"
        config["use_reference"] = self.use_ref_check.isChecked()

        # 表单上没有、但配置里可能有的字段（markings / appearance_en / sprite / icon 等）
        # 必须原样带回去：_collect 只返回表单值的话，从面板保存一次就会把它们抹掉。
        if self.current_id:
            existing = character_store.load_raw(self.current_id) or {}
            for key, value in existing.items():
                if key in config or key in ("name",):
                    continue
                config[key] = value
        return config

    def new_character(self):
        self.current_id = None
        self.pending_sprite = None
        for key, editor in self.fields.items():
            if isinstance(editor, QTextEdit):
                editor.setPlainText("")
            else:
                editor.setText("")
        self.fields["user_call"].setText("你")
        self.fields["relationship"].setText("朋友")
        self.pending_refs = []
        self.saved_refs = []
        self.use_ref_check.setChecked(True)
        self._set_combo(self.style_combo, "chibi")
        self._set_combo(self.species_combo, "auto")
        self._refresh_ref_hint()
        self.title_label.setText("新建角色")
        self._refresh_preview(None)
        self.status.setText("填好名字和性格，再放一张透明立绘就行")
        self.fields["name"].setFocus()

    def save(self, silent=False):
        config = self._collect()
        name = config.get("name")
        if not name:
            QMessageBox.warning(self, "还差一步", "先给角色起个名字吧。")
            return None
        is_new = self.current_id is None
        char_id = self.current_id or character_store.slug_for(name)
        config["sprite"] = ""
        existing = character_store.load_raw(char_id) or {}
        if existing.get("sprite"):
            config["sprite"] = existing["sprite"]

        # 换立绘：旧图先留一份，表情坐标失效时能退回去
        sprite_replaced = False
        if self.pending_sprite:
            old_path = character_store.sprite_path(char_id)
            if os.path.exists(old_path):
                backup = os.path.join(character_store.char_dir(char_id), "sprite_prev.png")
                try:
                    shutil.copy2(old_path, backup)
                except OSError:
                    pass
                sprite_replaced = not _same_image(old_path, self.pending_sprite)

        # 参考图：新选的复制进角色目录；没新选就沿用已存的
        os.makedirs(character_store.char_dir(char_id), exist_ok=True)
        if self.pending_refs:
            saved = character_store.save_references(char_id, self.pending_refs)
            config["references"] = saved or self.saved_refs
        else:
            config["references"] = self.saved_refs or existing.get("references") or []
        if not config["references"]:
            config.pop("references", None)

        # 编辑已有角色时不要抢走「当前角色」；只有新建才切过去
        character_store.save_character(
            char_id, config, sprite_source=self.pending_sprite, make_active=is_new)
        self.current_id = char_id
        self.pending_sprite = None
        self.pending_refs = []
        self.reload_list(select_id=char_id)

        saved = character_store.load_raw(char_id) or {}
        portrait_prompt, system_prompt = save_prompt_files(saved)
        # 每个角色自己的提示词也留一份，方便单独取用
        with open(os.path.join(character_store.char_dir(char_id), "prompt.txt"), "w", encoding="utf-8") as handle:
            handle.write(system_prompt)
        set_memory_file(os.path.join(BASE_DIR, "memory", f"chat_history_{char_id}.json"))

        if not silent:
            sprite = character_store.first_existing_sprite(char_id, saved)
            tip = "已保存。点「放到桌面上」就能看到它。" if sprite else "已保存，但还没有立绘：桌宠启动会失败。"
            # 改的正是桌面上的那个角色：重启桌宠让它立刻用上新设定
            if char_id == character_store.active_id():
                display = saved.get("name") or char_id
                if restart_desktop_pet(char_id):
                    tip = f"「{display}」的设定已保存，桌宠已重启，马上生效。"
                else:
                    tip = f"「{display}」的设定已保存。桌宠现在没在运行，打开后就是新设定。"
            self.status.setText(tip)

        if sprite_replaced:
            self._ask_rebuild_expressions(char_id)
        return char_id

    # ------------------------------------------------------------ 换形象后重建表情

    def _ask_rebuild_expressions(self, char_id):
        """立绘换了，五官贴图必须重画：贴图坐标是按旧立绘算的，只按宽度缩放必然错位"""
        folder = character_store.char_dir(char_id)
        if not os.path.isdir(os.path.join(folder, "expressions")):
            return          # 本来就没做过表情，不用问
        answer = QMessageBox.question(
            self, "表情要重画吗",
            "立绘换了，之前的表情贴图是按旧立绘的五官位置画的，\n"
            "直接套上去眉毛和嘴会错位。\n\n"
            "现在按新立绘重新定位五官、重画 11 张表情吗？（约 1 分钟）\n"
            "旧立绘留在 sprite_prev.png，不满意可以换回去。",
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.status.setText("表情没重画，暂时会错位：右侧「重画表情」可随时补上")
            return
        self.rebuild_expressions(char_id)

    def rebuild_expressions(self, char_id=None):
        char_id = char_id or self.current_id
        if not char_id:
            return
        if not character_store.first_existing_sprite(char_id):
            QMessageBox.warning(self, "还没有立绘", "先选一张立绘并保存，再来重画表情。")
            return
        progress = QProgressDialog("正在按新立绘重新定位五官……", "取消", 0, 0, self)
        progress.setWindowTitle("重画表情")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.show()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        self._expr_worker = ExpressionRebuildWorker(char_id, self)
        self._expr_worker.done.connect(
            lambda ok, message: self._on_expressions_rebuilt(char_id, ok, message, progress))
        self._expr_worker.start()

    def _on_expressions_rebuilt(self, char_id, ok, message, progress):
        QApplication.restoreOverrideCursor()
        progress.close()
        if not ok:
            QMessageBox.warning(self, "表情重画失败", message)
            return
        if char_id == character_store.active_id():
            restart_desktop_pet(char_id)
        self.status.setText("表情已按新立绘重画完成")
        QMessageBox.information(self, "表情已更新", "11 张表情已按新立绘重画，桌宠已重启。")

    def launch_pet(self):
        char_id = self.save(silent=True)
        if not char_id:
            return
        config = character_store.load_raw(char_id) or {}
        if not character_store.first_existing_sprite(char_id, config):
            QMessageBox.warning(
                self, "缺少立绘",
                "这个角色还没有透明立绘。\n先点「选择立绘图片…」，或「把白底变成透明」。",
            )
            return

        avail = sysinfo.available_mb()
        if avail is not None and avail < 1300:
            QMessageBox.warning(
                self, "内存不太够",
                f"现在只剩 {avail} MB 可用内存，而桌宠要先加载约 5GB 的对话模型。\n\n"
                "建议先关掉浏览器/游戏/其他大程序再试，或者直接用命令行版先聊起来。",
            )
            return

        character_store.set_active(char_id)
        python_exe = sys.executable
        executable = python_exe.replace("python.exe", "pythonw.exe") if python_exe.endswith("python.exe") else python_exe
        script = os.path.join(BASE_DIR, "desktop_pet.py")
        try:
            subprocess.Popen([executable, script, "--character", char_id], cwd=BASE_DIR)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "启动失败", f"{exc}\n\n可改用 run_desktop_pet.bat 启动。")
            return
        self.status.setText(f"已把「{config.get('name')}」放到桌面上，看看右下角～")
        self.reload_list(select_id=char_id)

    def delete_character(self):
        if not self.current_id:
            return
        config = character_store.load_raw(self.current_id) or {}
        name = config.get("name") or self.current_id
        if QMessageBox.question(self, "删除角色", f"确定删除「{name}」吗？立绘和聊天记录都会一起删掉。") != QMessageBox.StandardButton.Yes:
            return
        history = os.path.join(BASE_DIR, "memory", f"chat_history_{self.current_id}.json")
        if os.path.exists(history):
            os.remove(history)
        character_store.delete_character(self.current_id)
        self.current_id = None
        self.reload_list()
        self.status.setText(f"已删除「{name}」")

    # ------------------------------------------------------------ 立绘相关

    # ------------------------------------------------------------ 参考图

    def add_references(self):
        """选 1~3 张参考图，保存时复制进角色目录"""
        room = 3 - len(self._all_refs())
        if room <= 0:
            QMessageBox.information(self, "已经有 3 张了", "参考图最多 3 张，先清空再加。")
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, f"选择参考图（还能加 {room} 张）", os.path.join(BASE_DIR, "assets"),
            "图片 (*.png *.webp *.jpg *.jpeg)",
        )
        if not paths:
            return
        self.pending_refs.extend(paths[:room])
        self._refresh_ref_hint()

    def clear_references(self):
        self.pending_refs = []
        self.saved_refs = []
        self._refresh_ref_hint()

    def _all_refs(self):
        return list(self.saved_refs) + [os.path.basename(p) for p in self.pending_refs]

    def _refresh_ref_hint(self):
        items = self._all_refs()
        if not items:
            self.ref_hint.setText("参考图：未添加（可选，用来锁住配色和花纹）")
            return
        names = "、".join(items[:3])
        tail = "（保存后生效）" if self.pending_refs else ""
        self.ref_hint.setText(f"参考图 {len(items)} 张：{names}{tail}")

    def pick_sprite(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择立绘图片", os.path.join(BASE_DIR, "assets"),
            "图片 (*.png *.webp *.jpg *.jpeg)",
        )
        if not path:
            return
        self.pending_sprite = path
        self._refresh_preview(path)
        self.sprite_hint.setText(f"待保存：{os.path.basename(path)}")
        self.status.setText("点「保存」后这张图会复制进角色目录")

    def make_transparent(self):
        source = self.pending_sprite
        if not source:
            source, _ = QFileDialog.getOpenFileName(
                self, "选择白底图片", os.path.join(BASE_DIR, "assets"),
                "图片 (*.png *.webp *.jpg *.jpeg)",
            )
        if not source:
            return
        target = os.path.splitext(source)[0] + "_transparent.png"
        script = os.path.join(BASE_DIR, "tools", "make_transparent.py")
        self.status.setText("正在抠图……")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            cmd = [sys.executable, script, source, target]
            if self.trim_check.isChecked():
                cmd.append("--trim-inset")
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=180, cwd=BASE_DIR,
                errors="replace",
            )
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "抠图失败", str(exc))
            return
        QApplication.restoreOverrideCursor()
        if result.returncode != 0 or not os.path.exists(target):
            QMessageBox.warning(self, "抠图失败", (result.stdout or "") + (result.stderr or ""))
            return
        self.pending_sprite = target
        self._refresh_preview(target)
        self.sprite_hint.setText(f"待保存：{os.path.basename(target)}")
        self.status.setText("抠好了，记得点「保存」")

    def generate_portrait(self):
        char_id = self.save(silent=True)
        if not char_id:
            # 保存失败时静默 return 会让按钮看起来「没反应」，这里必须说清原因
            QMessageBox.warning(
                self, "先保存角色",
                "保存这一步没成功，所以没开始生成。\n\n"
                "检查一下「名字」是否填了，或者看 logs/creator_panel.log 里的报错。",
            )
            return
        # 生图要 5~6GB 显存，对话模型正占着时必须先让出来，否则 SDXL 会 OOM 或出黑图
        from core import llama_runtime
        if llama_runtime.is_server_up(timeout=1):
            if QMessageBox.question(
                self, "要先让出显存",
                "本地对话模型正占着 5~6GB 显存，SDXL 生图也需要这么多，\n"
                "两者同时跑会显存不足、出黑图或直接失败。\n\n"
                "现在先关掉对话模型来生成立绘吗？（生成完点「放到桌面上」会重新拉起它）",
            ) != QMessageBox.StandardButton.Yes:
                return
            llama_runtime.force_stop()
            time.sleep(2)

        avail = sysinfo.available_mb()
        if avail is not None and avail < 4000:
            QMessageBox.warning(
                self, "内存不太够",
                f"现在只剩 {avail} MB 可用内存，本地生图（ComfyUI + SDXL）大约需要 5GB。\n\n"
                "建议先关掉浏览器/游戏等占内存的程序再回来生成。",
            )
            return
        style_label = self.style_combo.currentText()
        refs = self._all_refs()
        if refs and self.use_ref_check.isChecked():
            ref_text = f"参考图 {len(refs)} 张（{', '.join(refs[:3])}）会约束配色与花纹"
        elif refs:
            ref_text = "已关闭参考图，这次按文字描述生成"
        else:
            ref_text = "没有参考图，按文字描述生成"
        if QMessageBox.question(
            self, "本地生成立绘",
            f"用 ComfyUI + SDXL 生成「{style_label}」立绘，首次启动要等一会儿。\n\n"
            f"{ref_text}。\n继续吗？",
        ) != QMessageBox.StandardButton.Yes:
            return
        self.status.setText("正在调用本地 ComfyUI，可能要几分钟……")
        QApplication.processEvents()      # 不刷一次，界面会一直停在按下前的样子
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = subprocess.run(
                [sys.executable, os.path.join(BASE_DIR, "tools", "generate_portrait.py")],
                capture_output=True, text=True, timeout=1800, cwd=BASE_DIR,
                errors="replace",
            )
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "生成失败", str(exc))
            return
        QApplication.restoreOverrideCursor()
        self.status.setText("生成结束，看输出目录 assets/oc_portraits/")
        QMessageBox.information(
            self, "生成结束",
            (result.stdout or "")[-800:]
            + "\n\n下一步：满意就点「选择立绘图片…」选中它并保存；"
              "不满意可以调人设再生成一次。",
        )


LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_PATH = os.path.join(LOG_DIR, "creator_panel.log")
logger = logging.getLogger("creator_panel")


PET_PID_PATH = os.path.join(BASE_DIR, "assets", "pet.pid")


def _running_pet_pid():
    """读桌宠写的 PID 文件，并核实那个 PID 确实是桌面桌宠。

    不用 psutil.process_iter()：实测 psutil 7.x 在 Windows 枚举不到 pythonw，
    但按 PID 直接访问是正常的，所以「PID 文件 + 按 PID 校验」最可靠。
    """
    try:
        with open(PET_PID_PATH, "r", encoding="utf-8") as handle:
            pid = int(handle.read().strip())
    except Exception:              # noqa: BLE001
        return None
    try:
        import psutil
    except ImportError:
        return None
    try:
        if not psutil.pid_exists(pid):
            # 进程已不在：清掉残留的 PID 文件，避免以后误判
            try:
                os.remove(PET_PID_PATH)
            except OSError:
                pass
            return None
        proc = psutil.Process(pid)
        cmd = proc.cmdline()
    except Exception:              # noqa: BLE001
        return None
    if any("desktop_pet.py" in str(part) for part in cmd):
        return pid
    return None


def _launch_pet_process(char_id):
    python_exe = sys.executable
    executable = (python_exe.replace("python.exe", "pythonw.exe")
                  if python_exe.endswith("python.exe") else python_exe)
    script = os.path.join(BASE_DIR, "desktop_pet.py")
    subprocess.Popen([executable, script, "--character", char_id], cwd=BASE_DIR)


def restart_desktop_pet(char_id):
    """桌宠正在跑就重启它，让改完的设定立刻生效；返回是否真的重启了。

    对话模型是独立的本地服务（端口 8090），桌宠重启只是重连，不会重新加载
    几个 GB 的模型，所以这里重启很轻，不会卡很久。
    """
    pid = _running_pet_pid()
    if not pid:
        return False
    try:
        import psutil
        proc = psutil.Process(pid)
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except Exception:          # noqa: BLE001
            proc.kill()
    except Exception:              # noqa: BLE001
        pass
    # 等旧进程真正退出、释放单实例锁，否则新实例会以为「已有实例在运行」
    try:
        import psutil
        for _ in range(20):
            if not psutil.pid_exists(pid):
                break
            time.sleep(0.1)
    except Exception:              # noqa: BLE001
        pass
    try:
        _launch_pet_process(char_id)
    except Exception as exc:       # noqa: BLE001
        logger.error("重启桌宠失败：%s", exc)
        return False
    return True


def setup_logging():
    """pythonw 没有控制台，出错会静默退出，所以日志必须落盘。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)

    crash_stream = open(os.path.join(LOG_DIR, "crash.log"), "a", encoding="utf-8")
    faulthandler.enable(file=crash_stream)
    # pythonw 下 stdout/stderr 是 None，任何 print 都会把进程搞崩，先兜住
    if sys.stdout is None:
        sys.stdout = open(os.path.join(LOG_DIR, "creator_panel.out"), "a", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = open(os.path.join(LOG_DIR, "creator_panel.err"), "a", encoding="utf-8", buffering=1)

    def _hook(exc_type, exc_value, exc_tb):
        logger.error("未捕获异常：\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        logging.shutdown()

    sys.excepthook = _hook
    logger.info("=" * 60)
    logger.info("启动创作台 python=%s", sys.version.split()[0])


def main():
    setup_logging()
    app = None
    try:
        app = QApplication(sys.argv)
        app.setApplicationName("桌宠创作台")
        # 从桌宠右键「修改人设…」打开时，直接选中那个角色
        initial_id = None
        if "--character" in sys.argv:
            index = sys.argv.index("--character")
            if index + 1 < len(sys.argv):
                initial_id = sys.argv[index + 1]
        panel = CreatorPanel(initial_id=initial_id)

        # 显式给窗口一个屏幕内的位置和尺寸：
        # 某些情况下 Qt 算出的初始几何会让 Windows 把窗口当成最小化窗口藏到 -25600。
        screen = app.primaryScreen().availableGeometry()
        width = min(1040, max(760, screen.width() - 120))
        height = min(680, max(520, screen.height() - 120))
        panel.resize(width, height)
        panel.move(
            screen.x() + (screen.width() - width) // 2,
            screen.y() + (screen.height() - height) // 2,
        )
        panel.show()
        panel.setWindowState(panel.windowState() & ~Qt.WindowState.WindowMinimized)
        panel.raise_()
        panel.activateWindow()
        logger.info(
            "窗口已显示 geometry=%s screen=%s",
            panel.geometry().getRect(),
            screen.getRect(),
        )
        sys.exit(app.exec())
    except Exception:
        logger.error("启动失败：\n%s", traceback.format_exc())
        logging.shutdown()
        raise


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
Mouse-To-Key Mapping 配置存储模块（纯标准库）。

config.json 格式:
{
  "version": 2,
  "mappings": {
    "L": "Space",
    "R": "Z",
    "X1": "X",
    "X2": "C"
  }
}

支持按键: A-Z 与 Space，共 27 个。
"""

from __future__ import annotations

import json
import os
import time

CONFIG_VERSION = 2
CONFIG_FILENAME = "config.json"

BUTTON_ORDER = ("L", "R", "X1", "X2")
BUTTON_LABELS = {
    "L": "鼠标左键",
    "R": "鼠标右键",
    "X1": "鼠标侧键 1",
    "X2": "鼠标侧键 2",
}
BUTTON_SUBLABELS = {
    "L": "Mouse Button 1（左键）",
    "R": "Mouse Button 2（右键）",
    "X1": "Mouse Button 4（XBUTTON1）",
    "X2": "Mouse Button 5（XBUTTON2）",
}
BUTTON_SHORT_LABELS = {"L": "左键", "R": "右键", "X1": "侧键1", "X2": "侧键2"}

TARGET_KEYS = tuple(chr(ord("A") + i) for i in range(26)) + ("Space",)
DEFAULT_MAPPING = {"L": "Space", "R": "Z", "X1": "X", "X2": "C"}


class ConfigValidationError(ValueError):
    """配置文件内容不符合要求。"""


def normalize_target(value: object) -> str:
    """将单个按键值规范化为 A-Z 或 Space；非法值抛出 ConfigValidationError。"""
    if not isinstance(value, str):
        raise ConfigValidationError(f"按键值必须是字符串: {value!r}")
    raw = value.strip()
    if raw.lower() == "space":
        return "Space"
    if len(raw) == 1 and raw.upper() in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        return raw.upper()
    raise ConfigValidationError(f"不支持的键盘按键: {value!r}（仅支持 A-Z 与 Space）")


def normalize_mapping(mapping: object) -> dict[str, str]:
    """校验并规范化按键映射字典，返回新的 dict（不修改入参）。"""
    if not isinstance(mapping, dict):
        raise ConfigValidationError("mappings 必须是 JSON 对象")
    result: dict[str, str] = {}
    for button in BUTTON_ORDER:
        if button not in mapping:
            raise ConfigValidationError(f"缺少鼠标按键映射项: {button}")
        result[button] = normalize_target(mapping[button])
    return result


def mapping_from_document(data: object) -> dict[str, str]:
    """从完整配置文档对象中提取映射。"""
    if not isinstance(data, dict):
        raise ConfigValidationError("配置文件顶层必须是 JSON 对象")
    if "mappings" not in data:
        raise ConfigValidationError("配置文件缺少 mappings 字段")
    return normalize_mapping(data["mappings"])


def default_mapping() -> dict[str, str]:
    return dict(DEFAULT_MAPPING)


def format_mapping(mapping: dict[str, str]) -> str:
    return ", ".join(f"{b}={mapping.get(b, '?')}" for b in BUTTON_ORDER)


def mapping_summary_zh(mapping: dict[str, str]) -> str:
    return "，".join(
        f"{BUTTON_SHORT_LABELS[b]}={mapping.get(b, '?')}" for b in BUTTON_ORDER
    )


def save_config(mapping: dict[str, str], path: str) -> tuple[bool, str]:
    """
    原子化写入配置文件。成功返回 (True, "")，失败返回 (False, 错误信息)。
    写入前会完整校验，校验失败不会改动原文件。
    """
    try:
        normalized = normalize_mapping(mapping)
    except ConfigValidationError as exc:
        return False, str(exc)

    document = {
        "version": CONFIG_VERSION,
        "mappings": {b: normalized[b] for b in BUTTON_ORDER},
    }
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
        return True, ""
    except OSError as exc:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False, str(exc)


def _backup_bad_file(path: str) -> str | None:
    """把损坏的配置文件备份为 config.json.bad（失败返回 None）。"""
    backup = path + ".bad"
    try:
        os.replace(path, backup)
        return backup
    except OSError:
        return None


def load_config(path: str) -> tuple[dict[str, str], str, str]:
    """
    读取配置文件。

    返回 (mapping, status, message):
      status:
        - "loaded"              读取成功
        - "created"             文件不存在，已自动创建默认配置
        - "created_write_failed" 文件不存在，使用默认配置但创建失败
        - "recovered"           文件损坏/内容无效，已备份并恢复默认配置（或尝试恢复）
        - "unreadable"          文件无法读取，已使用默认配置（message 含详情）
      message: 适合向用户展示的提示；无需提示时为空字符串。
    """
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = f.read()
    except FileNotFoundError:
        ok, err = save_config(DEFAULT_MAPPING, path)
        if ok:
            return default_mapping(), "created", ""
        return (
            default_mapping(),
            "created_write_failed",
            "未找到配置文件，已使用默认映射，但创建 config.json 失败：\n"
            f"{err}\n\n程序仍可正常使用，请检查 D:\\MoMo_Plugin 目录写入权限。",
        )
    except OSError as exc:
        ok, err = save_config(DEFAULT_MAPPING, path)
        if ok:
            msg = (
                "无法读取配置文件，已恢复为默认映射并重写 config.json。\n\n"
                f"详细信息：{exc}"
            )
        else:
            msg = (
                "无法读取配置文件，已使用默认映射，但无法写入 config.json。\n\n"
                f"读取错误：{exc}\n写入错误：{err}\n\n"
                "请检查 D:\\MoMo_Plugin 目录及 config.json 的权限。"
            )
        return default_mapping(), "unreadable", msg

    try:
        data = json.loads(raw)
        mapping = mapping_from_document(data)
        return mapping, "loaded", ""
    except (json.JSONDecodeError, ConfigValidationError, UnicodeError) as exc:
        backup = _backup_bad_file(path)
        ok, err = save_config(DEFAULT_MAPPING, path)
        if isinstance(exc, json.JSONDecodeError):
            reason = f"JSON 格式错误（第 {exc.lineno} 行第 {exc.colno} 列）"
        else:
            reason = str(exc)
        lines = [
            "配置文件损坏或内容无效，已恢复为默认映射。",
            "",
            f"原因：{reason}",
        ]
        if backup:
            lines.append(f"原文件已备份为：{os.path.basename(backup)}")
        else:
            lines.append("原文件备份失败，已直接覆盖为默认配置。")
        if not ok:
            lines.append(f"警告：默认配置写入失败：{err}")
        return default_mapping(), "recovered", "\n".join(lines)


def config_path_for_dir(app_dir: str) -> str:
    return os.path.join(app_dir, CONFIG_FILENAME)


def backup_filename_hint() -> str:
    return CONFIG_FILENAME + ".bad"


def now_stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")
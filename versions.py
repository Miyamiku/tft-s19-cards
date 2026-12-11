"""为每份快照保留来源自己的版本标识。"""
import re

# 已核实的历史补丁映射，按接口数据 ID 精确匹配。
TACTICS_PATCHES = {"16243": "19.1d"}

APP_VERSION = "v2026.12.11.1"


def tactics_version(snapshot, patch=None):
    key = snapshot.get("patch") if patch is None else patch
    label = (snapshot.get("patch_labels") or {}).get(str(key))
    if not label or not re.fullmatch(r"\d+\.\d+[a-z]?", label):
        label = TACTICS_PATCHES.get(str(key))
    if label and re.fullmatch(r"\d+\.\d+[a-z]?", label):
        return f"{label}（数据 ID {key}）"
    return f"数据 ID {key}（补丁名未知）" if key is not None else "版本未知"


def guide_version(value):
    match = re.search(r"\bv?(\d+\.\d+[a-z]?)\b", str(value or ""))
    return match[1] if match else "版本未知"

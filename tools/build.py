# -*- coding: utf-8 -*-
"""构建 Mouse-To-Key Mapping.exe（PyInstaller 单文件、无控制台窗口）。"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "momo_plugin.py")
ASSETS = os.path.join(ROOT, "assets")
ICON = os.path.join(ASSETS, "app.ico")
OUT_EXE = os.path.join(ROOT, "Mouse-To-Key Mapping.exe")

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=(2, 0, 0, 0),
    prodvers=(2, 0, 0, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404b0',
        [StringStruct('CompanyName', 'Mouse-To-Key Mapping'),
         StringStruct('FileDescription', 'Mouse-To-Key Mapping 2.0 - 可自定义鼠标按键映射工具 (F1 开关)'),
         StringStruct('FileVersion', '2.0.0.0'),
         StringStruct('InternalName', 'Mouse-To-Key Mapping'),
         StringStruct('LegalCopyright', 'Mouse-To-Key Mapping'),
         StringStruct('OriginalFilename', 'Mouse-To-Key Mapping.exe'),
         StringStruct('ProductName', 'Mouse-To-Key Mapping'),
         StringStruct('ProductVersion', '2.0.0.0')])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""


def main() -> int:
    # 1) 生成图标
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_icons.py")], check=True)

    # 2) PyInstaller 打包
    tmp_root = os.path.join(tempfile.gettempdir(), "mouse_to_key_mapping_build")
    if os.path.exists(tmp_root):
        shutil.rmtree(tmp_root, ignore_errors=True)
    os.makedirs(tmp_root, exist_ok=True)
    version_file = os.path.join(tmp_root, "version_info.txt")
    with open(version_file, "w", encoding="utf-8") as f:
        f.write(VERSION_INFO)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "Mouse-To-Key Mapping",
        "--icon", ICON,
        "--add-data", f"{ASSETS};assets",
        "--version-file", version_file,
        "--distpath", os.path.join(tmp_root, "dist"),
        "--workpath", os.path.join(tmp_root, "work"),
        "--specpath", tmp_root,
        "--exclude-module", "tkinter",
        "--exclude-module", "PIL",
        "--exclude-module", "unittest",
        "--exclude-module", "pydoc",
        "--exclude-module", "doctest",
        SRC,
    ]
    print("[build] running PyInstaller ...")
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0:
        print("[build] PyInstaller failed with code", proc.returncode)
        return proc.returncode

    built = os.path.join(tmp_root, "dist", "Mouse-To-Key Mapping.exe")
    if not os.path.exists(built):
        print("[build] built exe not found:", built)
        return 1
    shutil.copy2(built, OUT_EXE)

    data = open(OUT_EXE, "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    print(f"[build] OK -> {OUT_EXE}")
    print(f"[build] size = {len(data):,} bytes ({len(data) / 1024 / 1024:.2f} MB)")
    print(f"[build] sha256 = {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
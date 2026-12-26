# -*- coding: utf-8 -*-
"""config_store 单元测试：创建、读取、保存、损坏恢复与校验。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import config_store as cs  # noqa: E402


class ConfigStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="momo_cfg_")
        self.path = os.path.join(self.tmp.name, "config.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_missing_file_creates_default(self) -> None:
        mapping, status, msg = cs.load_config(self.path)
        self.assertEqual(status, "created")
        self.assertEqual(msg, "")
        self.assertEqual(mapping, cs.DEFAULT_MAPPING)
        self.assertTrue(os.path.exists(self.path))
        with open(self.path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(doc["version"], 2)
        self.assertEqual(doc["mappings"], cs.DEFAULT_MAPPING)
        # 再次读取应是 loaded，默认映射保持不变
        mapping2, status2, msg2 = cs.load_config(self.path)
        self.assertEqual((status2, msg2, mapping2), ("loaded", "", cs.DEFAULT_MAPPING))

    def test_target_set_has_27_keys(self) -> None:
        self.assertEqual(len(cs.TARGET_KEYS), 27)
        self.assertEqual(cs.TARGET_KEYS[:26], tuple(chr(ord("A") + i) for i in range(26)))
        self.assertEqual(cs.TARGET_KEYS[-1], "Space")

    def test_save_and_load_custom_roundtrip(self) -> None:
        custom = {"L": "A", "R": "Space", "X1": "Y", "X2": "Q"}
        ok, err = cs.save_config(custom, self.path)
        self.assertTrue(ok, err)
        mapping, status, msg = cs.load_config(self.path)
        self.assertEqual((status, msg, mapping), ("loaded", "", custom))
        # 磁盘文件内容可读且包含版本号
        with open(self.path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(doc["version"], 2)
        self.assertEqual(doc["mappings"], custom)

    def test_save_normalizes_lowercase_and_space_case(self) -> None:
        ok, err = cs.save_config({"L": " a ", "R": "z", "X1": "SPACE", "X2": "c"}, self.path)
        self.assertTrue(ok, err)
        mapping, status, _ = cs.load_config(self.path)
        self.assertEqual(status, "loaded")
        self.assertEqual(mapping, {"L": "A", "R": "Z", "X1": "Space", "X2": "C"})

    def test_save_rejects_invalid_target_and_keeps_old_file(self) -> None:
        ok, _ = cs.save_config(cs.DEFAULT_MAPPING, self.path)
        self.assertTrue(ok)
        before = open(self.path, "rb").read()
        for bad in ("Ctrl", "AA", "", "Enter", 123, None):
            mapping = dict(cs.DEFAULT_MAPPING)
            mapping["L"] = bad  # type: ignore[assignment]
            ok, err = cs.save_config(mapping, self.path)
            self.assertFalse(ok, f"应拒绝非法目标 {bad!r}")
            self.assertTrue(err)
        self.assertEqual(open(self.path, "rb").read(), before)

    def test_corrupt_json_recovers_default_and_backs_up(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{ this is not valid json !!!")
        mapping, status, msg = cs.load_config(self.path)
        self.assertEqual(status, "recovered")
        self.assertEqual(mapping, cs.DEFAULT_MAPPING)
        self.assertIn("损坏", msg)
        self.assertIn("config.json.bad", msg)
        backup = self.path + ".bad"
        self.assertTrue(os.path.exists(backup))
        self.assertIn("not valid json", open(backup, "r", encoding="utf-8").read())
        # 已重写为合法默认配置
        mapping2, status2, _ = cs.load_config(self.path)
        self.assertEqual((status2, mapping2), ("loaded", cs.DEFAULT_MAPPING))

    def test_invalid_schema_or_target_recovers_default(self) -> None:
        bad_docs = [
            {"mappings": {"L": "A", "R": "B", "X1": "C"}},  # 缺键
            {"mappings": {"L": "A", "R": "B", "X1": "C", "X2": "Ctrl"}},  # 非法值
            {"mappings": {"L": "A", "R": "B", "X1": "C", "X2": 5}},  # 非字符串
            {"mapping": {"L": "A", "R": "B", "X1": "C", "X2": "D"}},  # 缺 mappings
            ["A", "B", "C", "D"],
        ]
        for doc in bad_docs:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            mapping, status, msg = cs.load_config(self.path)
            self.assertEqual(status, "recovered", f"doc={doc!r}")
            self.assertEqual(mapping, cs.DEFAULT_MAPPING)
            self.assertTrue(msg)
            self.assertTrue(os.path.exists(self.path + ".bad"))

    def test_utf8_bom_supported(self) -> None:
        with open(self.path, "w", encoding="utf-8-sig") as f:
            json.dump({"version": 2, "mappings": {"L": "M", "R": "N", "X1": "O", "X2": "P"}}, f)
        mapping, status, _ = cs.load_config(self.path)
        self.assertEqual(status, "loaded")
        self.assertEqual(mapping, {"L": "M", "R": "N", "X1": "O", "X2": "P"})

    def test_unreadable_path_returns_default_with_message(self) -> None:
        # 将目录当作配置文件路径，触发无法读取/无法写入
        mapping, status, msg = cs.load_config(self.tmp.name)
        self.assertEqual(mapping, cs.DEFAULT_MAPPING)
        self.assertEqual(status, "unreadable")
        self.assertTrue(msg)
        # 不应遗留临时文件
        leftovers = [n for n in os.listdir(self.tmp.name) if ".tmp." in n]
        self.assertEqual(leftovers, [])

    def test_four_buttons_can_each_bind_every_target(self) -> None:
        for button in cs.BUTTON_ORDER:
            for target in cs.TARGET_KEYS:
                mapping = dict(cs.DEFAULT_MAPPING)
                mapping[button] = target
                ok, err = cs.save_config(mapping, self.path)
                self.assertTrue(ok, err)
                loaded, status, _ = cs.load_config(self.path)
                self.assertEqual(status, "loaded")
                self.assertEqual(loaded[button], target)
                # 其他三个按键不受影响
                for other in cs.BUTTON_ORDER:
                    if other != button:
                        self.assertEqual(loaded[other], cs.DEFAULT_MAPPING[other])


if __name__ == "__main__":
    unittest.main(verbosity=2)
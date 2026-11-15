#!/usr/bin/env python3
"""单元测试：scripts/generate_ssq.py 的 normalize_red7 逻辑（回归验证）。"""
import importlib.util
import sys
import unittest
from pathlib import Path

# 从 scripts/generate_ssq.py 动态加载（避免顶层执行 main）
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "generate_ssq.py"
spec = importlib.util.spec_from_file_location("generate_ssq", SCRIPT)
gen = importlib.util.module_from_spec(spec)
sys.modules["generate_ssq"] = gen
spec.loader.exec_module(gen)

normalize_red7 = gen.normalize_red7


class TestNormalizeRed7(unittest.TestCase):
    def test_dedup(self):
        """含重复号应去重，返回恰好 7 个不同号且升序。"""
        result = normalize_red7([4, 14, 18, 22, 26, 26, 29], list(range(1, 34)))
        self.assertEqual(len(result), 7)
        self.assertEqual(len(set(result)), 7)
        self.assertEqual(result, sorted(result))

    def test_truncate(self):
        """8 个号应截断到 7。"""
        result = normalize_red7([1, 2, 3, 4, 5, 6, 7, 8], list(range(1, 34)))
        self.assertEqual(len(result), 7)
        self.assertEqual(len(set(result)), 7)
        self.assertEqual(result, sorted(result))

    def test_fill(self):
        """5 个号应从 pool 补齐到 7，且补入的号来自 pool。"""
        pool = [10, 20, 30, 40, 50, 60, 70, 80]
        result = normalize_red7([1, 2, 3, 4, 5], pool)
        self.assertEqual(len(result), 7)
        self.assertEqual(len(set(result)), 7)
        # 补入的号必须来自 pool
        filled = [n for n in result if n not in [1, 2, 3, 4, 5]]
        for n in filled:
            self.assertIn(n, pool)

    def test_invalid_raises(self):
        """无法补足到 7（pool 太小且无可用号）应抛 AssertionError。"""
        with self.assertRaises(AssertionError):
            normalize_red7([1, 2, 3], [1, 2, 3, 4, 5])  # 最多 5 个可用，凑不满 7


if __name__ == "__main__":
    unittest.main(verbosity=2)

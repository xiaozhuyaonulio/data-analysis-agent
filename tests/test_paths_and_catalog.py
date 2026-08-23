from __future__ import annotations

import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from data_analysis_agent.catalog import CatalogBuilder
from data_analysis_agent.errors import InputChanged, PathViolation, RunDirectoryError, UnsupportedInput
from data_analysis_agent.paths import PathGuard, sha256_file


class PathAndCatalogTests(unittest.TestCase):
    def test_csv_catalog_is_read_only_and_has_safe_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "中文数据.csv"
            source.write_text("类别,数值\n甲,1\n乙,\n乙,2\n", encoding="utf-8")
            before = sha256_file(source)

            catalog = CatalogBuilder(PathGuard(root)).build(["中文数据.csv"])
            ref = catalog.refs[0]

            self.assertEqual(ref.row_count, 3)
            self.assertEqual(ref.column_count, 2)
            self.assertEqual(ref.columns[1].missing_count, 1)
            self.assertEqual(before, sha256_file(source))
            safe = ref.to_safe_payload_dict()
            self.assertNotIn("relative_path", safe)
            self.assertNotIn("sha256", safe)

    def test_xlsx_is_supported_and_xls_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xlsx = root / "book.xlsx"
            pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_excel(xlsx, index=False)
            catalog = CatalogBuilder(PathGuard(root)).build(["book.xlsx"])
            self.assertEqual(catalog.refs[0].file_format, "xlsx")

            old_xls = root / "old.xls"
            old_xls.write_bytes(b"not an xls")
            with self.assertRaises(PathViolation):
                CatalogBuilder(PathGuard(root)).build(["old.xls"])

    def test_path_escape_and_unsupported_file_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
            root = Path(temp)
            outside_file = Path(outside) / "outside.csv"
            outside_file.write_text("a\n1\n", encoding="utf-8")
            (root / "note.txt").write_text("x", encoding="utf-8")
            guard = PathGuard(root)

            with self.assertRaises(PathViolation):
                guard.select_input(outside_file)
            with self.assertRaises(PathViolation):
                guard.select_input("note.txt")

    def test_symlink_input_is_rejected_when_platform_can_create_it(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "target.csv"
            link = root / "link.csv"
            target.write_text("a\n1\n", encoding="utf-8")
            try:
                os.symlink(target, link)
            except (OSError, NotImplementedError):
                self.skipTest("当前 Windows 权限不允许创建测试符号链接")
            with self.assertRaises(PathViolation):
                PathGuard(root).select_input(link)

    def test_duplicate_or_empty_headers_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "duplicate.csv").write_text("a,a\n1,2\n", encoding="utf-8")
            (root / "empty.csv").write_text("a,\n1,2\n", encoding="utf-8")
            builder = CatalogBuilder(PathGuard(root))
            with self.assertRaises(UnsupportedInput):
                builder.build(["duplicate.csv"])
            with self.assertRaises(UnsupportedInput):
                builder.build(["empty.csv"])

    def test_run_directory_creation_is_exclusive_under_race(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            guard = PathGuard(temp)
            barrier = threading.Barrier(6)

            def create() -> str:
                barrier.wait()
                try:
                    return str(guard.create_run_directory("same-run"))
                except RunDirectoryError:
                    return "rejected"

            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(lambda _: create(), range(6)))
            self.assertEqual(sum(result != "rejected" for result in results), 1)

    def test_new_output_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            guard = PathGuard(temp)
            run_dir = guard.create_run_directory("run-output")
            target = guard.write_new_text(run_dir, "tables/result.txt", "first")
            with self.assertRaises(RunDirectoryError):
                guard.write_new_text(run_dir, "tables/result.txt", "second")
            self.assertEqual(target.read_text(encoding="utf-8"), "first")

    def test_source_change_invalidates_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("a\n1\n", encoding="utf-8")
            catalog = CatalogBuilder(PathGuard(root)).build(["data.csv"])
            source.write_text("a\n2\n", encoding="utf-8")
            with self.assertRaises(InputChanged):
                catalog.verify_unchanged()


if __name__ == "__main__":
    unittest.main()

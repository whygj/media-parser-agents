"""内核护栏：解析内核必须与记录下来的上游清单逐文件一致（"功能不变"是二创的硬约束）。"""
import os
import tempfile
import unittest

from tests.kernel_manifest import KERNEL_PATHS, content_digest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "upstream-kernel.sha256")


def load_manifest(path):
    recorded = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle.read().splitlines():
            if line.strip():
                digest, _, kernel_path = line.partition("  ")
                recorded[kernel_path] = digest
    return recorded


def kernel_files(root):
    found = set()
    for path in KERNEL_PATHS:
        full = os.path.join(root, path)
        if os.path.isfile(full):
            found.add(path)
            continue
        for base, dirs, files in os.walk(full):
            dirs[:] = [name for name in dirs if name != "__pycache__"]
            found.update(
                os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/")
                for name in files
            )
    return found


def kernel_mismatches(root, recorded):
    problems = [
        f"内核目录里多出或缺少了文件：{path}"
        for path in sorted(kernel_files(root) ^ set(recorded))
    ]
    for path, expected in sorted(recorded.items()):
        full = os.path.join(root, *path.split("/"))
        if os.path.isfile(full):
            with open(full, "rb") as handle:
                if content_digest(handle.read()) != expected:
                    problems.append(f"内核文件被改动：{path}")
    return problems


class KernelUntouchedTest(unittest.TestCase):
    def test_kernel_matches_recorded_upstream_tree(self):
        self.assertEqual(kernel_mismatches(ROOT, load_manifest(MANIFEST)), [])

    def test_guard_reports_changed_added_and_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "src", "parsers"))
            with open(os.path.join(tmp, "src", "parsers", "a.py"), "wb") as handle:
                handle.write(b"print('changed')\n")
            with open(os.path.join(tmp, "src", "parsers", "extra.py"), "wb") as handle:
                handle.write(b"")
            recorded = {
                "src/parsers/a.py": content_digest(b"print('original')\n"),
                "configs/x.json": content_digest(b"{}"),
            }
            problems = kernel_mismatches(tmp, recorded)
        self.assertEqual(problems, [
            "内核目录里多出或缺少了文件：configs/x.json",
            "内核目录里多出或缺少了文件：src/parsers/extra.py",
            "内核文件被改动：src/parsers/a.py",
        ])

    def test_digest_ignores_line_endings_only(self):
        self.assertEqual(content_digest(b"a\r\nb\r\n"), content_digest(b"a\nb\n"))
        self.assertNotEqual(content_digest(b"a\nb\n"), content_digest(b"a\n b\n"))


if __name__ == "__main__":
    unittest.main()

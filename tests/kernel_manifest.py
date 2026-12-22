"""生成内核清单 upstream-kernel.sha256：把某个上游提交里内核路径下的每个文件按内容哈希记下来。

用法（仓库根目录）：python -m tests.kernel_manifest <上游提交> <输出文件>
合并上游之后重新生成一次，连同合并结果一起提交。
"""
import hashlib
import subprocess
import sys

# 解析内核：二创全程不改这些路径下的任何文件
KERNEL_PATHS = ("src/parsers", "src/parser_factory.py", "src/utils", "utils", "configs")


def content_digest(data):
    """换行先归一成 LF 再取 sha256：不同平台检出时的 CRLF/LF 差异不算改动，与 git 入库时的归一一致。"""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def kernel_digests(commit):
    """产出 (仓库相对路径, 内容哈希)，取的是提交里的原始 blob，不受本机换行设置影响。"""
    listing = subprocess.run(
        ["git", "ls-tree", "-r", "-z", commit, "--", *KERNEL_PATHS],
        check=True, capture_output=True,
    ).stdout
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        blob = meta.split()[2].decode("ascii")
        data = subprocess.run(
            ["git", "cat-file", "blob", blob], check=True, capture_output=True,
        ).stdout
        yield path.decode("utf-8"), content_digest(data)


def write_manifest(commit, output):
    lines = [f"{digest}  {path}" for path, digest in sorted(kernel_digests(commit))]
    with open(output, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    return len(lines)


if __name__ == "__main__":
    print(f"{write_manifest(sys.argv[1], sys.argv[2])} files")

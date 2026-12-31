"""List local scene candidates. Only --hash reads complete files. Python 3.9+."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

GROUPS = {
    "image": "jpg jpeg png webp gif bmp avif heic heif tiff tif exr hdr dng tga psd ktx2 dds",
    "video": "mp4 mov m4v mkv avi webm mpg mpeg mts m2ts",
    "model": "blend glb gltf obj fbx dae stl ply usd usda usdc usdz abc 3dm skp ifc 3ds",
    "drawing": "dxf dwg svg ai eps",
    "document": "pdf md txt csv docx pptx xlsx",
    "material": "mtl sbsar mtlx",
    "point_cloud": "las laz e57 pcd xyz",
    "archive": "zip 7z rar tar gz",
}
FORMATS = {ext: name for name, values in GROUPS.items() for ext in values.split()}
SKIP = {"__pycache__", "node_modules", "venv", "cache", "caches", "thumbs.db",
        "system volume information", "$recycle.bin", "deriveddatacache"}
CHUNK = 1024 * 1024


def redirected(info):
    # Windows directory junctions and cloud reparse points can leave the selected tree.
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def dimensions(header):
    """Encoded raster size, before EXIF rotation. Never decompress untrusted pixels."""
    def num(pos, width, order="little"):
        return int.from_bytes(header[pos:pos+width], order)

    if header.startswith(b"\x89PNG\r\n\x1a\n") and header[12:16] == b"IHDR" and len(header) >= 24:
        return num(16, 4, "big"), num(20, 4, "big")
    if header[:6] in (b"GIF87a", b"GIF89a") and len(header) >= 10:
        return num(6, 2), num(8, 2)
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP" and len(header) >= 30:
        codec = header[12:16]
        if codec == b"VP8X":
            return 1 + num(24, 3), 1 + num(27, 3)
        if codec == b"VP8L" and header[20] == 47:
            return 1 + (num(21, 4) & 16383), 1 + ((num(21, 4) >> 14) & 16383)
        if codec == b"VP8 " and header[23:26] == b"\x9d\x01\x2a":
            return num(26, 2) & 16383, num(28, 2) & 16383
    if header[:2] == b"\xff\xd8":
        i = 2
        while i + 8 < len(header) and header[i] == 255:
            marker = header[i+1]
            if marker == 255:
                i += 1
                continue
            size = num(i+2, 2, "big")
            if marker in (217, 218) or size < 2:
                break
            if 192 <= marker <= 207 and marker not in (196, 200, 204) and size >= 8:
                return num(i+7, 2, "big"), num(i+5, 2, "big")
            i += 2 + size
    return None


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def describe(file, relative, kind, info, hashing):
    row = {"path": relative, "kind": kind, "bytes": info.st_size}
    if hashing or kind == "image":
        with file.open("rb") as stream:
            if fingerprint(os.fstat(stream.fileno())) != fingerprint(info):
                raise OSError("changed")
            header = stream.read(65536) if kind == "image" else b""
            if kind == "image":
                dims = dimensions(header)
                row["pixels"] = dims if dims and min(dims) > 0 else None
            if hashing:
                digest = hashlib.sha256(header)
                for block in iter(lambda: stream.read(CHUNK), b""):
                    digest.update(block)
                row["sha256"] = digest.hexdigest()
            if (fingerprint(os.fstat(stream.fileno())) != fingerprint(info)
                    or fingerprint(file.lstat()) != fingerprint(info)):
                raise OSError("changed")
    return row


def inventory(root, hashing=False):
    files, problems, skipped = [], [], Counter()
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            if redirected(folder.lstat()):
                skipped["link_or_reparse"] += 1
                continue
            with os.scandir(folder) as source:
                children = list(source)
        except OSError as error:
            problems.append({"path": folder.relative_to(root).as_posix(), "error": type(error).__name__})
            continue
        for entry in children:
            file = Path(entry.path)
            relative = file.relative_to(root).as_posix()
            try:
                if entry.name.startswith((".", "~$")) or entry.name.casefold() in SKIP:
                    skipped["hidden_or_cache"] += 1
                    continue
                # On Windows DirEntry.stat can omit both the device and the file ID.
                # Compare a full no-follow stat to the opened handle, not the directory cache.
                info = file.lstat()
                if redirected(info):
                    skipped["link_or_reparse"] += 1
                elif stat.S_ISDIR(info.st_mode):
                    pending.append(file)
                else:
                    kind = FORMATS.get(file.suffix[1:].lower())
                    if kind and stat.S_ISREG(info.st_mode):
                        files.append(describe(file, relative, kind, info, hashing))
                    else:
                        skipped["other"] += 1
            except OSError as error:
                reason = "changed" if error.args == ("changed",) else type(error).__name__
                problems.append({"path": relative, "error": reason})
    files.sort(key=lambda x: x["path"])
    problems.sort(key=lambda x: x["path"])
    by_digest = defaultdict(list)
    if hashing:
        for row in files:
            by_digest[row["sha256"]].append(row["path"])
    return {
        "schema": 1, "hashed": hashing,
        "counts": dict(sorted(Counter(row["kind"] for row in files).items())),
        "skipped": dict(sorted(skipped.items())), "files": files,
        "duplicates": [v for v in by_digest.values() if len(v) > 1] if hashing else None,
        "errors": problems,
    }


def main():
    parser = argparse.ArgumentParser(description="只读清点指定目录的三维场景候选资料，输出 UTF-8 JSON。")
    parser.add_argument("folder", type=Path, help="已授权的本地资料目录")
    parser.add_argument("--hash", action="store_true", help="流式读取候选原件，按 SHA-256 分组")
    args = parser.parse_args()
    root = args.folder.absolute()
    try:
        if any(redirected(p.lstat()) for p in (*reversed(root.parents), root)):
            parser.error("根目录或上级路径包含链接，请改用实际资料目录。")
        if not root.is_dir():
            parser.error("需要输入目录。")
    except OSError:
        parser.error("无法访问指定目录。")
    result = inventory(root, args.hash)
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2)+"\n").encode("utf-8"))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

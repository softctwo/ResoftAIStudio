"""Private pipe protocol used by the local encrypted vault. No HTTP routes."""

from __future__ import annotations

from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import sqlite3
import stat
import sys
import time
import zipfile

from .vault_inventory import (
    DATABASE,
    MAX_ENTRIES,
    MAX_FILE,
    MAX_TOTAL,
    Content,
    Invalid,
    copy_file,
    inventory,
    readonly,
    snapshot,
    transfer,
)

FORMAT = "regpilot-workspace-1"
MANIFEST = "workspace.json"


class _Pipe:
    """Sequential ZIP output even when a Windows pipe reports a constant offset."""

    def __init__(self, out):
        self.out = out
        self.offset = 0

    def tell(self):
        return self.offset

    def write(self, data):
        block = memoryview(data)
        while block:
            count = self.out.write(block)
            if not count:
                raise OSError("备份输出管道中断")
            self.offset += count
            block = block[count:]
        return len(data)

    def flush(self):
        self.out.flush()


def emit(message):
    print(json.dumps(message, ensure_ascii=True), file=sys.stderr, flush=True)


def step(callback, phase, i=0, total=0):
    if callback and (not total or i in (0, total) or i % max(1, total // 100) == 0):
        callback(dict(phase=phase, current=i, total=total))


def _pack(archive, root, rel, expected):
    with archive.open(rel, "w", force_zip64=True) as output:
        return copy_file(root, rel, expected, output)


def backup(root, stream=None, callback=None):
    """stream=None checks the same inventory without creating any archive."""
    if not root.is_dir():
        raise Invalid("找不到工作区目录")
    now = int(time.time())
    step(callback, "snapshot")
    with TemporaryDirectory(prefix="regpilot-inventory-") as directory:
        temp = Path(directory)
        files, counters = snapshot(root, temp)
        with (
            zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1)
            if stream is not None
            else nullcontext()
        ) as archive:
            with (temp / DATABASE).open("rb") as source:
                if archive:
                    with archive.open(DATABASE, "w", force_zip64=True) as output:
                        database = transfer(source, output)
                else:
                    database = transfer(source)
            size = database.size
            step(callback, "files", 0, len(files))
            for i, (name, expected) in enumerate(files.items(), 1):
                entry = _pack(archive, root, name, expected) if archive else copy_file(root, name, expected)
                size += entry.size
                if size > MAX_TOTAL:
                    raise Invalid("工作区总量超过单份备份容量限制")
                step(callback, "files", i, len(files))
            result = dict(created=now, counts=counters, size=size, files=len(files) + 1)
            if archive:
                manifest = dict(format=FORMAT, sha=database.sha, **result)
                archive.writestr(MANIFEST, json.dumps(manifest, sort_keys=True))
    return result


def _directory(archive):
    names = set()
    size = 0
    if len(archive.filelist) > MAX_ENTRIES + 2 or archive.comment:
        raise Invalid("归档目录无效")
    for f in archive.infolist():
        if (
            f.filename != f.orig_filename
            or f.filename in names
            or f.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or f.flag_bits & 1
            or f.file_size < 1
            or f.file_size > MAX_FILE
            or stat.S_IFMT(f.external_attr >> 16) not in (0, stat.S_IFREG)
        ):
            raise Invalid("归档中存在重复、不支持或过大的文件")
        names.add(f.filename)
        if f.filename != MANIFEST:
            size += f.file_size
    if not {DATABASE, MANIFEST} <= names:
        raise Invalid("归档缺少数据库或清单，请核对文件完整性")
    if size > MAX_TOTAL or archive.getinfo(MANIFEST).file_size > 16_384:
        raise Invalid("归档总量或清单大小超过限制")
    data = json.loads(archive.read(MANIFEST))
    if (
        not isinstance(data, dict)
        or set(data) != {"format", "sha", "created", "size", "files", "counts"}
        or data["format"] != FORMAT
        or type(data["created"]) is not int
        or not 0 < data["created"] <= 253402300799
        or data["size"] != size
        or data["files"] != len(names) - 1
    ):
        raise Invalid("备份清单或格式版本不匹配")
    return data, names


def _load(archive, name, expected, location):
    item = archive.getinfo(name)
    if expected.size is not None and expected.size != item.file_size:
        raise Invalid("归档文件长度不匹配")
    if location is not None:
        location.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        archive.open(item) as source,
        location.open("xb") if location is not None else nullcontext() as output,
    ):
        actual = transfer(source, output, limit=item.file_size)
        if actual.sha != expected.sha or actual.size != item.file_size:
            raise Invalid("归档文件与登记摘要不一致")
        if output:
            output.flush()
            os.fsync(output.fileno())


def _install(temp: Path, destination: Path):
    if os.name == "nt":
        # On Windows rename refuses an existing target, including an empty
        # directory. Avoid creating a reservation that would block installation.
        try:
            temp.rename(destination)
        except FileExistsError:
            raise Invalid("恢复目录已存在，请指定全新目录") from None
        return
    # Reserve an absent name exclusively. The data-bearing directory replaces
    # only our own empty reservation, on the same filesystem.
    try:
        destination.mkdir(mode=0o700)
    except FileExistsError:
        raise Invalid("恢复目录已存在，请指定全新目录") from None
    try:
        temp.replace(destination)
    except OSError:
        destination.rmdir()
        raise


def restore(source, destination=None, callback=None, *, local=False):
    """Check a fully authenticated archive. Never use extractall or archive path names as destinations."""
    if destination is not None:
        if destination.is_symlink() or destination.exists() or not destination.parent.is_dir():
            raise Invalid("请在已有父目录下指定不存在的新恢复目录")
    step(callback, "inventory")
    with (
        zipfile.ZipFile(source, "r") as archive,
        TemporaryDirectory(
            dir=destination.parent if destination else None, prefix=".regpilot-review-"
        ) as directory,
    ):
        temp = Path(directory) / "data"
        manifest, names = _directory(archive)
        dbfile = temp / DATABASE
        _load(archive, DATABASE, Content(manifest["sha"]), dbfile)
        with closing(readonly(dbfile, True)) as db:
            files, counters = inventory(db, sealed=True)
        if set(files) | {DATABASE, MANIFEST} != names or manifest["counts"] != counters:
            raise Invalid("材料与主库登记不一致，禁止恢复")
        if local and counters["team"]:
            raise Invalid("团队工作区须由服务器管理员用恢复命令处理，不能作为单人工作区启用")
        step(callback, "verify", 0, len(files))
        for i, (rel, expected) in enumerate(files.items(), 1):
            _load(archive, rel, expected, temp / rel if destination else None)
            step(callback, "verify", i, len(files))
        if destination:
            _install(temp, destination)
    return {k: manifest[k] for k in ("created", "counts", "size", "files")}


def main(args):
    os.umask(0o077)
    try:
        op, location, *extra = args
        if op in ("create", "check") and not extra and (op == "check" or not sys.stdout.isatty()):
            result = backup(
                Path(location).resolve(), _Pipe(sys.stdout.buffer) if op == "create" else None, emit
            )
        elif (op == "verify" and not extra) or (op in ("restore", "local-restore") and len(extra) == 1):
            result = restore(
                Path(location),
                Path(extra[0]).absolute() if extra else None,
                emit,
                local=op == "local-restore",
            )
        else:
            raise Invalid("请使用公开入口 python3 -m server.vault")
        emit(dict(result=result))
        return 0
    except Invalid as exc:
        emit(dict(error=str(exc)))
    except (
        sqlite3.Error,
        zipfile.BadZipFile,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        EOFError,
        OverflowError,
    ):
        emit(dict(error="工作区文件或数据库不完整，请核实版本和备份来源"))
    except OSError:
        emit(dict(error="文件操作失败，请检查路径权限与磁盘空间"))
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

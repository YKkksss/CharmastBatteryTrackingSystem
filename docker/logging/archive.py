import errno
import json
import os
import re
import stat
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path


SEGMENT_NAME = re.compile(r"pbdmps-log-([0-9]{20})\.ndjson")
LOCK_NAME = ".pbdmps-archive.lock"


@dataclass(slots=True)
class Segment:
    path: Path
    size: int


def encode_record(record: dict) -> bytes:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "backslashreplace") + b"\n"


def bounded_record(record: dict, limit: int) -> bytes:
    encoded = encode_record(record)
    if len(encoded) <= limit:
        return encoded

    metadata = {
        key: record[key][:128]
        for key in ("time", "timestamp", "received_at", "environment", "service", "source", "stream", "hostname")
        if isinstance(record.get(key), str)
    }
    clipped = {**metadata, "truncated": True, "message": ""}
    if len(encode_record(clipped)) > limit:
        clipped = {"truncated": True, "message": ""}

    message = record.get("message")
    if not isinstance(message, str):
        message = encoded.decode("utf-8").rstrip("\n")

    low = 0
    high = min(len(message), limit)
    while low < high:
        middle = (low + high + 1) // 2
        clipped["message"] = message[:middle]
        if len(encode_record(clipped)) <= limit:
            low = middle
        else:
            high = middle - 1
    clipped["message"] = message[:low]
    return encode_record(clipped)


def lock_directory(path: Path) -> int:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if path.is_symlink():
        raise ValueError(f"日志锁文件不能是链接：{path}")
    fd = os.open(path, flags, 0o600)
    try:
        details = os.fstat(fd)
        if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
            raise ValueError(f"日志锁文件无效：{path}")
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        os.close(fd)
        if error.errno in {errno.EACCES, errno.EAGAIN}:
            raise RuntimeError(f"已有归档进程正在使用 {path.parent}") from error
        raise
    except BaseException:
        os.close(fd)
        raise
    return fd


def recover_tail(path: Path, size: int) -> int:
    with path.open("r+b", buffering=0) as file:
        end = size
        while end:
            start = max(0, end - 8192)
            file.seek(start)
            newline = file.read(end - start).rfind(b"\n")
            if newline >= 0:
                end = start + newline + 1
                break
            end = start
        if end != size:
            file.truncate(end)
        return end


class LogArchive:
    def __init__(self, directory: str | Path, max_bytes: int, segment_bytes: int):
        if not 64 <= segment_bytes <= max_bytes:
            raise ValueError("日志分段容量必须在 64 字节和归档容量之间")

        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.directory.is_symlink() or not self.directory.is_dir():
            raise ValueError(f"日志目录无效：{self.directory}")

        self.max_bytes = max_bytes
        self.segment_bytes = segment_bytes
        self._lock = threading.Lock()
        self._segments: deque[Segment] = deque()
        self._size = 0
        self._next_sequence = 0
        self._failed = False
        self._directory_lock: int | None = lock_directory(self.directory / LOCK_NAME)
        try:
            self._recover()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> "LogArchive":
        return self

    def __exit__(self, *exception) -> None:
        self.close()

    @property
    def usage_bytes(self) -> int:
        with self._lock:
            return self._size

    def _recover(self) -> None:
        for path in sorted(self.directory.iterdir()):
            match = SEGMENT_NAME.fullmatch(path.name)
            if not match:
                continue
            details = path.lstat()
            if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
                raise ValueError(f"日志归档文件无效：{path}")
            self._segments.append(Segment(path, details.st_size))
            self._size += details.st_size
            self._next_sequence = int(match[1]) + 1

        if self._segments:
            latest = self._segments[-1]
            size = recover_tail(latest.path, latest.size)
            self._size += size - latest.size
            latest.size = size
        self._make_room(0)

    def _make_room(self, size: int) -> None:
        while self._size + size > self.max_bytes:
            oldest = self._segments[0]
            oldest.path.unlink()
            self._segments.popleft()
            self._size -= oldest.size

    def append(self, record: dict) -> None:
        data = bounded_record(record, self.segment_bytes)
        with self._lock:
            if self._directory_lock is None:
                raise ValueError("日志归档已关闭")
            if self._failed:
                raise OSError(errno.EIO, "日志归档需要重新打开以恢复未完成的写入")
            self._make_room(len(data))
            if not self._segments or self._segments[-1].size + len(data) > self.segment_bytes:
                path = self.directory / f"pbdmps-log-{self._next_sequence:020d}.ndjson"
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                self._next_sequence += 1
                self._segments.append(Segment(path, 0))

            latest = self._segments[-1]
            with latest.path.open("ab", buffering=0) as file:
                try:
                    if file.write(data) != len(data):
                        raise OSError(errno.EIO, "日志记录未完整写入")
                except OSError:
                    try:
                        file.truncate(latest.size)
                    except OSError:
                        self._failed = True
                        size = os.fstat(file.fileno()).st_size
                        self._size += size - latest.size
                        latest.size = size
                        raise
                    raise
            latest.size += len(data)
            self._size += len(data)

    def close(self) -> None:
        with self._lock:
            if self._directory_lock is not None:
                os.close(self._directory_lock)
                self._directory_lock = None

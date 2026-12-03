"""Storage backends for snapshot images.

``StorageBackend`` is the extension point: implement it for S3-compatible
object storage (``save``/``read``/``delete``/``exists``/``prune``) and select
it in ``build_storage``.  Keys are always *relative*, forward-slash paths such
as ``camera_01/2026-12-02/snapshot_..._face.jpg``; the database stores keys, not
absolute paths.
"""
from __future__ import annotations

import os
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath

from app.utils.logger import get_logger

log = get_logger(__name__)


class StorageError(Exception):
    pass


class StorageBackend(ABC):
    @abstractmethod
    def save(self, key: str, data: bytes) -> None: ...

    @abstractmethod
    def read(self, key: str) -> bytes: ...

    @abstractmethod
    def delete(self, key: str) -> bool: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    def prune(self) -> int:
        """Optional housekeeping (e.g. remove empty directories). Returns items removed."""
        return 0


def _check_key(key: str) -> PurePosixPath:
    p = PurePosixPath(key)
    if p.is_absolute() or ".." in p.parts or not p.parts or "\\" in key:
        raise StorageError("invalid storage key")
    return p


class LocalFileStorage(StorageBackend):
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / _check_key(key)).resolve()
        if self.root not in path.parents:
            raise StorageError("key escapes storage root")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Atomic write: readers never observe a half-written image.
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=".part")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise StorageError(f"disk write failed: {exc.strerror or exc}") from exc

    def read(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise StorageError("file not found") from exc
        except OSError as exc:
            raise StorageError(f"disk read failed: {exc.strerror or exc}") from exc

    def delete(self, key: str) -> bool:
        try:
            self._path(key).unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise StorageError(f"disk delete failed: {exc.strerror or exc}") from exc

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except StorageError:
            return False

    def prune(self) -> int:
        """Remove empty date/camera directories (bottom-up)."""
        removed = 0
        for dirpath, _dirs, _files in os.walk(self.root, topdown=False):
            p = Path(dirpath)
            if p == self.root:
                continue
            try:
                p.rmdir()  # fails if not empty
                removed += 1
            except OSError:
                pass
        return removed


def build_storage(root: Path) -> StorageBackend:
    """Factory. Add e.g. an ``S3Storage`` here later and switch on a setting."""
    return LocalFileStorage(root)

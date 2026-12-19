"""Windows filesystem primitives. Only Task.tool is exposed to the caller."""
import ctypes as ct
from ctypes import wintypes as wt
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat


class Denied(Exception):
    """Stable, non-sensitive reason code."""


_TRACE = re.compile(r"\.harness-[a-f0-9]{32}\.jsonl", re.IGNORECASE)
_SHORT = re.compile(r"[^.]{1,6}~[0-9]+(?:\.[^.]{1,3})?")


def alias_target(name):
    # Both new directory and file aliases depend on NTFS allocation order.
    return any(len(p.partition(".")[0]) <= 8 and _SHORT.fullmatch(p)
               for p in name.split("/"))


class Listing(list):
    """Only safe files are iterable. Folder names and exclusions are separate."""
    def __init__(self):
        super().__init__()
        self.directories = []
        self.skipped = {}

    def as_dict(self):
        return {"files": list(self), "directories": self.directories, "skipped": self.skipped}


def relative(value):
    if type(value) is not str:
        raise Denied("UNSAFE_PATH")
    parts = value.replace("\\", "/").split("/")
    if any(not p or ":" in p or p in (".", "..") or os.path.isreserved(p) for p in parts):
        raise Denied("UNSAFE_PATH")
    return "/".join(parts)


def _safe_stat(path):
    info = path.lstat()
    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise Denied("UNSAFE_PATH")
    return info


# Open the entry itself. While pinned it cannot be renamed or deleted.
_kernel = ct.WinDLL("kernel32", use_last_error=True)
_open = _kernel.CreateFileW
_open.restype = wt.HANDLE
_open.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
_close = _kernel.CloseHandle
_close.argtypes = [wt.HANDLE]
_rename = _kernel.SetFileInformationByHandle
_rename.argtypes = [wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD]
_OPEN_REPARSE = 0x00200000
_BACKUP_SEMANTICS = 0x02000000
_DELETE_ACCESS = 0x10000  # Required by Windows to rename an open file.


@contextmanager
def _pin(path, *, moving=False):
    access = _DELETE_ACCESS if moving else 0
    share = 1 if moving else 3  # FILE_SHARE_READ, plus FILE_SHARE_WRITE for directories
    handle = _open(str(path), access, share, None, 3, _OPEN_REPARSE | _BACKUP_SEMANTICS, None)
    if handle == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        info = _safe_stat(path)
        if not moving and not stat.S_ISDIR(info.st_mode):
            raise Denied("UNSAFE_PATH")
        yield handle
    finally:
        _close(handle)


def _rename_exclusive(handle, target):
    # FILE_RENAME_INFO, FileRenameInfo=3. Zero flags forbid replacing an existing entry.
    class RenameInfo(ct.Structure):
        _fields_ = [("flags", wt.DWORD), ("root", wt.HANDLE),
                    ("length", wt.DWORD), ("name", wt.WCHAR * 1)]

    raw = str(target).encode("utf-16-le")
    buf = ct.create_string_buffer(ct.sizeof(RenameInfo) + len(raw))
    RenameInfo.from_buffer(buf).length = len(raw)
    ct.memmove(ct.addressof(buf) + RenameInfo.name.offset, raw, len(raw))
    if not _rename(handle, 3, buf, len(buf)):
        raise ct.WinError(ct.get_last_error())


@dataclass(frozen=True)
class Snapshot:
    path: str
    device: int
    inode: int
    size: int
    modified: int

    @property
    def metadata(self):
        return dict(name=self.path, extension=Path(self.path).suffix, size=self.size)

    @property
    def identity(self):
        return self.device, self.inode


class Scope:
    def __init__(self, root, *, separate_from=None):
        with ExitStack() as pins:
            self.root, self.identity, self._ancestors, self._canonical_root = self._walk(
                root, pins, separate_from, create=separate_from is not None)
            self._pins = pins.pop_all()

    def check_trace_dir(self, path):
        """Validate the same ancestry as the writer without creating a directory."""
        with ExitStack() as pins:
            self._walk(path, pins, self, create=False)

    @staticmethod
    def _walk(root, pins, separate_from, *, create):
        error = "INVALID_ROOT" if separate_from is None else "INVALID_TRACE_DIR"
        try:
            if not isinstance(root, (str, Path)) or not str(root).strip():
                raise Denied("INVALID_ROOT")
            path = Path(root)
            if (not path.is_absolute() or len(path.drive) != 2 or path.drive[1] != ":"
                    or len(path.parts) < 2):
                raise Denied("INVALID_ROOT")
            current = Path(path.anchor)
            anchor = _safe_stat(current)
            ancestors = {(anchor.st_dev, anchor.st_ino)}
            if separate_from is not None and separate_from.identity in ancestors:
                raise Denied(error)
            components = [relative(part) for part in path.parts[1:]]
            for part in components:
                current /= part
                if create:
                    try:
                        current.mkdir()
                    except FileExistsError:
                        pass
                try:
                    pins.enter_context(_pin(current))
                except FileNotFoundError:
                    # The folder exists. An absent suffix cannot be its ancestor.
                    # Every existing prefix has already been checked against it.
                    if separate_from is not None and not create:
                        return
                    raise
                info = _safe_stat(current)
                identity = info.st_dev, info.st_ino
                # Compare directory identities, including short paths and case aliases.
                if separate_from is not None and identity == separate_from.identity:
                    raise Denied(error)
                ancestors.add(identity)
            if separate_from is not None and identity in separate_from._ancestors:
                raise Denied(error)
            return current, identity, ancestors, current.resolve(strict=True)
        except (OSError, ValueError, Denied):
            raise Denied(error) from None

    def close(self):
        self._pins.close()

    @contextmanager
    def _parents(self, name, *, create=False):
        # Walk one component at a time, rejecting junctions before descending.
        current = self.root
        with ExitStack() as pins:
            for part in name.split("/")[:-1]:
                current /= part
                if create:
                    try:
                        current.mkdir()
                    except FileExistsError:
                        pass  # Inspect the entry below without following it.
                pins.enter_context(_pin(current))
            yield self.root / name

    def snapshot(self, name):
        name = relative(name)
        with self._parents(name) as path:
            info = _safe_stat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or _TRACE.fullmatch(path.name):
                raise Denied("UNSAFE_PATH")
            actual = path.resolve(strict=True).relative_to(self._canonical_root).as_posix()
            if actual.casefold() != name.casefold():
                raise Denied("UNSAFE_PATH")
            return Snapshot(actual, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)

    def _scan(self, path=None):
        prefix = "" if path is None else relative(path) + "/"
        entries = Listing()
        with self._parents(prefix + "_") as probe:
            for child in sorted(probe.parent.iterdir()):
                name = prefix + child.name
                try:
                    relative(name)
                    if stat.S_ISDIR(_safe_stat(child).st_mode):
                        entries.directories.append(name)
                    else:
                        entries.append(self.snapshot(name))
                except Denied as exc:
                    entries.skipped[name] = str(exc)
                except OSError:
                    entries.skipped[name] = "IO_ERROR"
        return entries

    def listing(self, path=None):
        result = self._scan(path)
        result[:] = [item.metadata for item in result]
        return result

    def inventory(self):
        """Rewalk only checked, non-reparse directories. Never read file contents."""
        pending = [None]
        files, skipped = {}, {}
        while pending:
            directory = pending.pop()
            try:
                page = self._scan(directory)
            except (Denied, OSError) as exc:
                if directory is None:
                    raise
                skipped[directory] = str(exc) if isinstance(exc, Denied) else "IO_ERROR"
                continue
            pending.extend(page.directories)
            files.update((item.path, item) for item in page)
            skipped.update(page.skipped)
        return files, skipped

    def has_entries(self):
        return next(self.root.iterdir(), None) is not None

    def occupied(self, target):
        target = relative(target)
        if "/" not in target or _TRACE.fullmatch(Path(target).name):
            raise Denied("UNSAFE_PATH")
        try:
            with self._parents(target) as path:
                _safe_stat(path)
                return True
        except FileNotFoundError:
            return False

    def move(self, original, target):
        if alias_target(target) or self.occupied(target):
            raise Denied("CONFLICT")
        with self._parents(original.path) as source, _pin(source, moving=True) as handle:
            if self.snapshot(original.path) != original:
                raise Denied("SOURCE_CHANGED")
            with self._parents(target, create=True) as destination:
                try:
                    _rename_exclusive(handle, destination)
                except FileExistsError:
                    raise Denied("CONFLICT") from None


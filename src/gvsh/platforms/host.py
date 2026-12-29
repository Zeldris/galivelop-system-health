"""What a machine answers to a call and not in a file: disk space and use, quotas and commands that only read."""

import contextlib
import ctypes
import errno
import os
import signal
import stat
import struct
import subprocess
from pathlib import Path

from gvsh.platforms.model import Folder

# quotactl_fd(2), the only quota call that takes a filesystem without a device, such as tmpfs. Linux 5.14.
SYS_QUOTACTL_FD = 443
Q_GETQUOTA_USER = 0x800007 << 8
# struct if_dqblk: block limits in KiB (hard, soft), bytes used, three inode fields, two grace times, valid mask.
DQBLK = struct.Struct("=8QI4x")
COMMAND_SECONDS = 10
TEXT_BYTES = 64 * 1024


def _quotactl_fd(descriptor: int, uid: int, answer: ctypes.Array) -> int:
    """The errno of asking for the quota of `uid`, 0 if `answer` was filled."""
    syscall = ctypes.CDLL(None, use_errno=True).syscall
    syscall.restype = ctypes.c_long
    done = syscall(
        ctypes.c_long(SYS_QUOTACTL_FD),
        ctypes.c_uint(descriptor),
        ctypes.c_uint(Q_GETQUOTA_USER),
        ctypes.c_uint(uid),
        answer,
    )
    return ctypes.get_errno() if done else 0


class Host:
    """The machine at `root`; commands always ask the running one. Every method raises OSError."""

    def __init__(self, root: Path = Path("/")) -> None:
        self._root = Path(root)

    def space(self, target: str) -> os.statvfs_result:
        """The filesystem that holds `target`."""
        return os.statvfs(self._root / target.lstrip("/"))

    def quota(self, target: str) -> tuple[int, int] | None:
        """(limit, used) in bytes of this user where `target` is, or None without a limit."""
        answer = ctypes.create_string_buffer(DQBLK.size)
        descriptor = os.open(self._root / target.lstrip("/"), os.O_PATH | os.O_CLOEXEC)
        try:
            failure = _quotactl_fd(descriptor, os.getuid(), answer)
        finally:
            os.close(descriptor)
        # ENOSYS is a filesystem without quotas, or a kernel without the call: that one does not see the bad descriptor.
        if failure == errno.ESRCH or (
            failure == errno.ENOSYS and _quotactl_fd(2**32 - 1, os.getuid(), answer) == errno.EBADF
        ):
            return None
        if failure:
            raise OSError(failure, os.strerror(failure))
        hard, soft, used, *_ = DQBLK.unpack(answer.raw)
        limit = hard or soft
        return (limit * 1024, used) if limit else None

    def folder(self, path: Path) -> Folder:
        """What is right in a directory, by its real path; a symbolic link is not one."""
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode):
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
        size, unread = self.allocated(info), 0
        folders, files, links = [], [], []
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        folders.append(entry.name)
                        continue
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    # Deleted since it was listed.
                    continue
                except OSError:
                    unread += 1
                    continue
                if stat.S_ISREG(info.st_mode):
                    files.append(entry.name)
                if info.st_nlink > 1:
                    links.append(((info.st_dev, info.st_ino), self.allocated(info)))
                else:
                    size += self.allocated(info)
        return Folder(size, tuple(folders), tuple(files), tuple(links), unread)

    def text(self, path: Path) -> bytes:
        """The content of a regular file of up to TEXT_BYTES; anything else is an OSError."""
        try:
            # Others may have put anything here: opening a pipe would wait for its writer, and a terminal be taken.
            descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY)
        except ValueError:
            # A name with a NUL, or that the filesystem's encoding does not have: no file can be called that.
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT)) from None
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))
            with open(descriptor, "rb", closefd=False) as file:
                content = file.read(TEXT_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(content) > TEXT_BYTES:
            raise OSError(errno.EFBIG, os.strerror(errno.EFBIG))
        return content

    @staticmethod
    def allocated(info: os.stat_result) -> int:
        """The bytes a file takes on the disk, which are not its length."""
        return info.st_blocks * 512

    def run(self, *command: str, seconds: int = COMMAND_SECONDS) -> str:
        """The output of a command that changes nothing; failing or taking too long is an OSError too."""
        # In a session of its own, so that its own children can be killed with it. A tool written in Python would leave
        # its compiled files next to its code, and some run from their own repository.
        with subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        ) as process:
            try:
                output, _ = process.communicate(timeout=seconds)
            except BaseException as error:
                # ProcessLookupError: all of them are gone already.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                if isinstance(error, subprocess.TimeoutExpired):
                    raise OSError(errno.EIO, str(error)) from None
                raise
        if process.returncode:
            raise OSError(errno.EIO, str(subprocess.CalledProcessError(process.returncode, command)))
        return output.decode("utf-8", "surrogateescape")

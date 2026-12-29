"""What a machine answers to a call and not in a file: filesystem space, quotas and commands that only read."""

import contextlib
import ctypes
import errno
import os
import signal
import struct
import subprocess
from pathlib import Path

# quotactl_fd(2), the only quota call that takes a filesystem without a device, such as tmpfs. Linux 5.14.
SYS_QUOTACTL_FD = 443
Q_GETQUOTA_USER = 0x800007 << 8
# struct if_dqblk: block limits in KiB (hard, soft), bytes used, three inode fields, two grace times, valid mask.
DQBLK = struct.Struct("=8QI4x")
COMMAND_SECONDS = 10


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

    def run(self, *command: str) -> str:
        """The output of a command that changes nothing; failing or taking too long is an OSError too."""
        # In a session of its own, so that its own children can be killed with it.
        with subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
        ) as process:
            try:
                output, _ = process.communicate(timeout=COMMAND_SECONDS)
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

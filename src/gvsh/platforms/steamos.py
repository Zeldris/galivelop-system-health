"""Adapter for SteamOS: a Linux whose system partition is replaced on update and with its own power control."""

from gvsh.platforms.linux import Linux
from gvsh.platforms.model import Answer


class SteamOS(Linux):
    """A SteamOS machine: an update replaces rootfs, and surviving is not permission to install anywhere."""

    name = "steamos"
    rootfs_survives = Answer.NO

    def _power_control(self) -> Answer:
        return self._executable("steamosctl")

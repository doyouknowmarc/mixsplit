"""Find USB sticks (macOS) and copy songs onto them without Mac clutter."""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
from pathlib import Path
from typing import Callable

WINDOWS_OK = {"msdos": "FAT32", "exfat": "exFAT"}


def _plist(verb: str, *args: str) -> dict:
    r = subprocess.run(["diskutil", verb, "-plist", *args], capture_output=True)
    return plistlib.loads(r.stdout) if r.returncode == 0 and r.stdout else {}


def volumes() -> list[dict]:
    """Mounted volumes on external, physical disks."""
    out = []
    listing = _plist("list", "external", "physical")
    for disk in listing.get("AllDisksAndPartitions", []):
        for part in disk.get("Partitions", []) or [disk]:
            mount = part.get("MountPoint")
            if not mount:
                continue
            d = _plist("info", part["DeviceIdentifier"])
            fs = d.get("FilesystemType", "")
            usage = shutil.disk_usage(mount)
            out.append({
                "name": Path(mount).name,
                "mount": mount,
                "device": part["DeviceIdentifier"],
                "filesystem": d.get("FilesystemUserVisibleName") or fs,
                "windows_ok": fs in WINDOWS_OK,
                "size": usage.total,
                "free": usage.free,
            })
    return out


def copy_albums(albums: list[tuple[str, Path]], mount: str,
                progress: Callable[[float, str], None] | None = None) -> int:
    """albums: [(folder name on the stick, local folder of MP3s)]. Returns files copied.

    Files already on the stick with the same size are skipped. `cp -X` leaves out the
    extended attributes that otherwise turn into ._ files on FAT32/exFAT.
    """
    root = Path(mount)
    if not root.is_dir():
        raise RuntimeError(f"{mount} is not mounted")
    files = [(name, f) for name, folder in albums for f in sorted(folder.glob("*.mp3"))]
    copied = 0
    for i, (name, f) in enumerate(files, 1):
        dest_dir = root / name
        dest_dir.mkdir(exist_ok=True)
        dest = dest_dir / f.name
        if not (dest.exists() and dest.stat().st_size == f.stat().st_size):
            subprocess.run(["cp", "-X", str(f), str(dest)], check=True)
            copied += 1
        if progress:
            progress(i / len(files), f"{name}/{f.name}")
    subprocess.run(["dot_clean", "-m", str(root)], capture_output=True)
    for dirpath, _, names in os.walk(root):
        if ".Spotlight-V100" in dirpath or ".fseventsd" in dirpath:
            continue
        for n in names:
            if n.startswith("._"):
                Path(dirpath, n).unlink(missing_ok=True)
    return copied

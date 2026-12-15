#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""Installs the pinned Antigravity binary (`agy`) under ~/.sssf/agy-bin/<version>/.

Usage: just agy-install [HUB]   (the recipe runs the hub's copy of this script)

It downloads this machine's URL from agy_guard.pin() (no flag or variable changes the URL), checks every member
of the tarball, copies the one member named agy_guard.AGY_MEMBER into a file it creates itself (never extract or
extractall), checks its sha256 against this machine's sha256 from agy_guard.pin(), and only then puts it at
agy_guard.binary_path() with mode 0555. It changes nothing when the pinned binary is already there. On a machine SSSF has no
pin for (not x86_64 or aarch64) it refuses before it creates a folder or downloads anything.
It refuses inside a run (SSSF_ADW_ID set).
"""

import hashlib
import os
import secrets
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agent_agy, agy_guard  # noqa: E402

MAX_DOWNLOAD = 1 << 30
TIMEOUT_SECONDS = 60


class Refused(Exception):
    pass


def installed() -> bool:
    """The pinned binary is at binary_path() (a sign-in isn't needed)."""
    try:
        agent_agy.check_install()
    except agent_agy.AgyNotInstalled:
        return False
    except agent_agy.AgyNotSignedIn:
        return True
    return True


def _own_folder(path: str) -> None:
    """Make `path` (0755) if missing; it must be a real folder of the engineer's."""
    if not os.path.lexists(path):
        os.mkdir(path, 0o755)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise Refused(f"{path} is not a real folder of yours (a link, a file or another user's): not touching it")


def download(url: str, dest: str) -> None:
    """Fetch `url` into a new file `dest`, at most MAX_DOWNLOAD bytes."""
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    total = 0
    with os.fdopen(fd, "wb") as out, urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
        for chunk in iter(lambda: response.read(1 << 20), b""):
            total += len(chunk)
            if total > MAX_DOWNLOAD:
                raise Refused(f"the download is over {MAX_DOWNLOAD} bytes: refusing it")
            out.write(chunk)


def check_members(archive: tarfile.TarFile, folder: str) -> list[tarfile.TarInfo]:
    """Refuse the whole archive on any link, special file or name that leaves `folder`. Returns the members."""
    members = archive.getmembers()
    for member in members:
        name = member.name
        if member.issym() or member.islnk():
            raise Refused(f"the archive has a link member ({name!r}): refusing it")
        if member.ischr() or member.isblk() or member.isfifo() or not (member.isreg() or member.isdir()):
            raise Refused(f"the archive has a member that is not a plain file or folder ({name!r}): refusing it")
        parts = name.split("/")
        target = os.path.normpath(os.path.join(folder, name))
        if os.path.isabs(name) or ".." in parts or not (target == folder or target.startswith(folder + os.sep)):
            raise Refused(f"the archive has a member outside its folder ({name!r}): refusing it")
    return members


def pick(members: list[tarfile.TarInfo]) -> tarfile.TarInfo:
    found = [m for m in members if m.isreg() and os.path.basename(m.name) == agy_guard.AGY_MEMBER]
    if len(found) != 1:
        names = ", ".join(sorted(m.name for m in members if m.isreg())) or "(none)"
        raise Refused(f"{len(found)} plain files in the archive are named {agy_guard.AGY_MEMBER!r}; it has: {names}. "
                      "Set agy_guard.AGY_MEMBER to the binary's name in a guard run.")
    return found[0]


def copy_member(archive: tarfile.TarFile, member: tarfile.TarInfo, dest: str) -> str:
    """Copy one member's bytes to a new file `dest`, hashing as it goes. Returns the sha256."""
    source = archive.extractfile(member)
    if source is None:
        raise Refused(f"can't read {member.name!r} from the archive")
    digest = hashlib.sha256()
    total = 0
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as out, source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            total += len(chunk)
            if total > MAX_DOWNLOAD:
                raise Refused(f"{member.name!r} is over {MAX_DOWNLOAD} bytes: refusing it")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def place(source: str, target: str) -> bool:
    """Copy `source` to a new file beside `target` (0555) and rename it onto `target`.
    Returns True when it replaced something that was there."""
    replaced = False
    if os.path.lexists(target):
        if stat.S_ISDIR(os.lstat(target).st_mode):
            raise Refused(f"{target} is a folder: not touching it")
        replaced = True
    tmp = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.{secrets.token_hex(6)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o555)
    try:
        with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, 0o555)
        os.replace(tmp, target)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise
    return replaced


def install() -> int:
    try:
        url, pinned = agy_guard.pin()
    except agy_guard.AgyGuardError as error:
        raise Refused(str(error)) from None
    target = agy_guard.binary_path()
    version_dir = os.path.dirname(target)
    bin_dir = os.path.dirname(version_dir)
    for folder in (os.path.dirname(bin_dir), bin_dir, version_dir):
        _own_folder(folder)
    work = tempfile.mkdtemp(prefix="sssf-agy-install-")
    try:
        archive_path = os.path.join(work, "download.tar.gz")
        download(url, archive_path)
        with tarfile.open(archive_path, "r:gz") as archive:
            member = pick(check_members(archive, work))
            staged = os.path.join(work, "antigravity")
            digest = copy_member(archive, member, staged)
        if digest != pinned:
            raise Refused(f"the binary's sha256 is {digest}, not the pinned {pinned}: nothing installed")
        replaced = place(staged, target)
        if replaced:
            print(f"replaced a file at {target} that didn't match the pinned binary")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not installed():
        raise Refused(f"installed {target}, but the check still fails")
    print(f"agy {agy_guard.AGY_VERSION} installed at {target}")
    print("next: `just agy-login`")
    return 0


def main(argv: list[str]) -> int:
    if os.environ.get("SSSF_ADW_ID"):
        print("Refusing: agy-install is the engineer's to run, outside an SSSF run (SSSF_ADW_ID is set).",
              file=sys.stderr)
        return 1
    try:
        if installed():
            print(f"agy {agy_guard.AGY_VERSION} is already installed at {agy_guard.binary_path()}")
            return 0
        return install()
    except Refused as error:
        print(f"Refusing: {error}", file=sys.stderr)
        return 1
    except (OSError, tarfile.TarError) as error:
        print(f"Refusing: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

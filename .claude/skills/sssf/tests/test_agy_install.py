"""`just agy-install`'s script (scripts/agy_install.py), against a tarball built in tmp_path.

No network and no socket: the URL is a file:// URI to a tarball the test makes, HOME is a temp folder, and the
pinned checksum and URL are patched. The real binary is never fetched.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_install.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import platform
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agy_guard  # noqa: E402

_spec = importlib.util.spec_from_file_location("agy_install", SKILL / "scripts" / "agy_install.py")
agy_install = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agy_install)

BINARY = b"#!/bin/sh\necho a stand-in binary\n"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Setup:
    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        self.home.mkdir()
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.delenv("SSSF_ADW_ID", raising=False)
        self.monkeypatch = monkeypatch
        self.workdirs: list[str] = []
        real = tempfile.mkdtemp

        def mkdtemp(*args, **kwargs):
            made = real(*args, **kwargs)
            self.workdirs.append(made)
            return made

        monkeypatch.setattr(agy_install.tempfile, "mkdtemp", mkdtemp)

    @property
    def target(self) -> str:
        return agy_guard.binary_path()

    def tarball(self, members=None, binary: bytes = BINARY, pin: bytes | None = None) -> None:
        """members: a list of (TarInfo-making callable) or None for one good member."""
        path = self.tmp / "agy.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for make in members if members is not None else [self.plain("pkg/antigravity", binary)]:
                make(archive)
        self.monkeypatch.setattr(agy_guard, "AGY_URL", path.as_uri())
        self.monkeypatch.setattr(agy_guard, "AGY_SHA256", digest(pin if pin is not None else binary))

    @staticmethod
    def plain(name: str, data: bytes):
        def make(archive):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(data))
        return make

    @staticmethod
    def special(name: str, kind: bytes, linkname: str = ""):
        def make(archive):
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = linkname
            archive.addfile(info)
        return make

    def gone(self) -> None:
        for folder in self.workdirs:
            assert not os.path.exists(folder), "the install's temp folder is left"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    return Setup(tmp_path, monkeypatch)


def test_a_matching_binary_is_installed_0555(setup, capsys):
    setup.tarball()
    assert agy_install.main([]) == 0
    info = os.lstat(setup.target)
    assert info.st_mode & 0o7777 == 0o555 and Path(setup.target).read_bytes() == BINARY
    assert "just agy-login" in capsys.readouterr().out
    setup.gone()
    assert not [n for n in os.listdir(os.path.dirname(setup.target)) if n.endswith(".tmp")]


def test_a_mismatched_binary_is_refused_and_nothing_is_left(setup, capsys):
    setup.tarball(pin=b"something else")
    assert agy_install.main([]) == 1
    assert not os.path.lexists(setup.target)
    assert "sha256" in capsys.readouterr().err
    setup.gone()


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "dotdot", "absolute", "fifo"])
def test_a_bad_member_refuses_the_archive(setup, kind, capsys):
    planted = setup.tmp / "planted"
    members = {
        "symlink": [Setup.special("pkg/link", tarfile.SYMTYPE, str(planted))],
        "hardlink": [Setup.special("pkg/link", tarfile.LNKTYPE, "pkg/antigravity")],
        "dotdot": [Setup.plain("../planted", b"x")],
        "absolute": [Setup.plain(str(planted), b"x")],
        "fifo": [Setup.special("pkg/pipe", tarfile.FIFOTYPE)],
    }[kind]
    setup.tarball([Setup.plain("pkg/antigravity", BINARY), *members])
    assert agy_install.main([]) == 1
    assert not os.path.lexists(setup.target) and not planted.exists()
    assert not (setup.tmp / "planted").exists() and not (setup.home / "planted").exists()
    assert capsys.readouterr().err.startswith("Refusing")
    setup.gone()


def test_inside_a_run_it_refuses_before_any_download(setup, monkeypatch, capsys):
    setup.tarball()
    monkeypatch.setenv("SSSF_ADW_ID", "adw1")
    monkeypatch.setattr(agy_install, "download", lambda *a, **k: pytest.fail("downloaded inside a run"))
    assert agy_install.main([]) == 1
    assert "SSSF_ADW_ID" in capsys.readouterr().err
    assert not os.path.lexists(setup.target) and setup.workdirs == []


def test_a_second_run_changes_nothing(setup, monkeypatch, capsys):
    setup.tarball()
    assert agy_install.main([]) == 0
    before = os.lstat(setup.target)
    capsys.readouterr()
    monkeypatch.setattr(agy_install, "download", lambda *a, **k: pytest.fail("downloaded again"))
    assert agy_install.main([]) == 0
    after = os.lstat(setup.target)
    assert "already installed" in capsys.readouterr().out
    assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)


def test_a_mismatched_file_already_there_is_replaced(setup, capsys):
    setup.tarball()
    os.makedirs(os.path.dirname(setup.target))
    Path(setup.target).write_bytes(b"old")
    assert agy_install.main([]) == 0
    assert Path(setup.target).read_bytes() == BINARY
    assert "replaced a file" in capsys.readouterr().out


def test_a_link_already_there_is_replaced_without_touching_its_target(setup):
    setup.tarball()
    victim = setup.tmp / "victim"
    victim.write_bytes(b"mine")
    os.makedirs(os.path.dirname(setup.target))
    os.symlink(victim, setup.target)
    assert agy_install.main([]) == 0
    assert not os.path.islink(setup.target) and Path(setup.target).read_bytes() == BINARY
    assert victim.read_bytes() == b"mine"


def test_a_link_for_agy_bin_refuses(setup, capsys):
    setup.tarball()
    elsewhere = setup.tmp / "elsewhere"
    elsewhere.mkdir()
    (setup.home / ".sssf").mkdir()
    os.symlink(elsewhere, setup.home / ".sssf" / "agy-bin")
    assert agy_install.main([]) == 1
    assert list(elsewhere.iterdir()) == [] and "Refusing" in capsys.readouterr().err


def test_no_member_with_the_name_refuses_and_lists_the_names(setup, capsys):
    setup.tarball([Setup.plain("pkg/other-name", BINARY), Setup.plain("pkg/readme", b"hi")])
    assert agy_install.main([]) == 1
    err = capsys.readouterr().err
    assert "pkg/other-name" in err and "pkg/readme" in err
    assert not os.path.lexists(setup.target)
    setup.gone()


# ── the pin by machine (run da35f082) ────────────────────────────────────────

X86_URL = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz"
ARM_URL = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-arm/cli_linux_arm64.tar.gz"
X86_SHA = "ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16"
ARM_SHA = "3939d744421f1dc2a201064330fc7b861d1647ea0ba6b76a8cb5641171b70932"


def fake_download(setup, monkeypatch) -> list[str]:
    """Replace download: record the URL and copy the test's tarball to dest."""
    setup.tarball()
    tarball = setup.tmp / "agy.tar.gz"
    urls: list[str] = []

    def download(url, dest):
        urls.append(url)
        Path(dest).write_bytes(tarball.read_bytes())

    monkeypatch.setattr(agy_install, "download", download)
    return urls


def test_on_aarch64_the_arm64_url_and_sha256_are_used(setup, monkeypatch, capsys):
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    urls = fake_download(setup, monkeypatch)
    monkeypatch.setattr(agy_guard, "AGY_URL", X86_URL)     # the x86_64 names are not read here
    monkeypatch.setattr(agy_guard, "AGY_URL_ARM64", ARM_URL)
    monkeypatch.setattr(agy_guard, "AGY_SHA256_ARM64", ARM_SHA)
    assert agy_install.main([]) == 1
    assert urls == [ARM_URL]
    assert ARM_SHA in capsys.readouterr().err
    assert not os.path.lexists(setup.target)
    setup.gone()


def test_on_aarch64_a_matching_binary_is_installed_0555(setup, monkeypatch):
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    fake_download(setup, monkeypatch)
    monkeypatch.setattr(agy_guard, "AGY_SHA256_ARM64", digest(BINARY))
    monkeypatch.setattr(agy_guard, "AGY_SHA256", "0" * 64)
    assert agy_install.main([]) == 0
    assert os.lstat(setup.target).st_mode & 0o7777 == 0o555


def test_on_x86_64_the_x86_64_url_and_sha256_are_used(setup, monkeypatch, capsys):
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    urls = fake_download(setup, monkeypatch)
    monkeypatch.setattr(agy_guard, "AGY_URL", X86_URL)
    monkeypatch.setattr(agy_guard, "AGY_SHA256", X86_SHA)
    assert agy_install.main([]) == 1
    assert urls == [X86_URL]
    assert X86_SHA in capsys.readouterr().err


def test_on_riscv64_it_refuses_before_creating_or_downloading_anything(setup, monkeypatch, capsys):
    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    monkeypatch.setattr(agy_install, "download", lambda *a, **k: pytest.fail("downloaded"))
    assert agy_install.main([]) == 1
    err = capsys.readouterr().err
    assert all(word in err for word in ("riscv64", "x86_64", "aarch64"))
    assert not (setup.home / ".sssf").exists() and setup.workdirs == []

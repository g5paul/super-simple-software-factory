"""scripts/openshell_image.py: the image tag and Containerfile `--sandbox openshell`
uses. `--print` and `--tag` run no Podman; `--tag` writes only the tag.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "openshell_image.py"
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import sandbox_openshell as osh  # noqa: E402


def run_script(tmp_path, data_dir=None, flags=("--print",), extra_env=None):
    home = tmp_path / "home"
    repo = home / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    if data_dir:
        config = repo / osh.CONFIG
        config.parent.mkdir(parents=True)
        config.write_text(f"defaults:\n  data_dir: {data_dir}\n")
    env = {**os.environ, "HOME": str(home), **(extra_env or {})}
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--repo", str(repo), *flags],
                          env=env, capture_output=True, text=True)
    return repo, home, done


def test_refuses_a_layout_with_no_shared_folder(tmp_path):
    outside = tmp_path / "outside"
    _, _, done = run_script(tmp_path, str(outside))
    assert done.returncode == 2
    assert "share no folder below the home folder" in done.stderr


def test_prints_the_image_for_a_normal_layout(tmp_path):
    repo, _, done = run_script(tmp_path)
    assert done.returncode == 0, done.stderr
    assert re.match(r"localhost/sssf-openshell:[0-9a-f]{12}\n", done.stdout)
    assert f"chown -R ubuntu:ubuntu {repo.resolve()}" in done.stdout
    assert "/usr/local/share/sssf/sssf_refuse.py" in done.stdout
    assert "/usr/local/share/sssf/sssf_rules.ts" in done.stdout
    assert "/usr/local/share/sssf/sssf_refuse " in done.stdout
    assert "--no-same-owner" in done.stdout


def test_the_script_and_provider_agree_on_the_tag(tmp_path):
    repo, home, done = run_script(tmp_path)
    os.environ["HOME"], old = str(home), os.environ["HOME"]
    try:
        tag = osh.image_tag(osh.folder_for(repo))
    finally:
        os.environ["HOME"] = old
    assert done.stdout.splitlines()[0] == tag


def expected(repo, home):
    """The tag and Containerfile the provider computes for `repo`, with HOME as the script saw it."""
    os.environ["HOME"], old = str(home), os.environ["HOME"]
    try:
        folder = osh.folder_for(repo)
        python = osh.image_python(repo)
        return osh.image_tag(folder, python), osh.containerfile(folder, python)
    finally:
        os.environ["HOME"] = old


def test_tag_is_exactly_the_tag_and_the_first_line_of_print(tmp_path):
    _, _, printed = run_script(tmp_path)
    repo, home, done = run_script(tmp_path, flags=("--tag",))
    tag, _ = expected(repo, home)
    assert done.returncode == 0 and done.stderr == ""
    assert done.stdout == tag + "\n"
    assert done.stdout == printed.stdout.splitlines()[0] + "\n"


def test_print_output_is_unchanged(tmp_path):
    repo, home, done = run_script(tmp_path)
    tag, text = expected(repo, home)
    assert done.stdout == tag + "\n" + text + "\n"


def test_help_says_what_each_flag_writes(tmp_path):
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "--help"],
                          capture_output=True, text=True)
    out = " ".join(done.stdout.split())
    assert done.returncode == 0
    assert "--tag" in out and "--print" in out and "for scripts" in out
    assert "only the tag" in out and "Containerfile" in out


def stub_podman(tmp_path):
    stub = tmp_path / "bin"
    stub.mkdir()
    log = tmp_path / "podman.log"
    (stub / "podman").write_text(f'#!/bin/sh\necho "$@" >> {log}\n')
    (stub / "podman").chmod(0o755)
    return log, {"PATH": f"{stub}:{os.environ['PATH']}"}


def test_tag_works_under_an_adw_id_and_runs_no_podman(tmp_path):
    log, path = stub_podman(tmp_path)
    _, _, done = run_script(tmp_path / "r", flags=("--tag",), extra_env={"SSSF_ADW_ID": "abc", **path})
    assert done.returncode == 0, done.stderr
    assert re.fullmatch(r"localhost/sssf-openshell:[0-9a-f]{12}\n", done.stdout)
    assert not log.exists()


def test_tag_runs_no_podman_outside_a_run_either(tmp_path):
    log, path = stub_podman(tmp_path)
    env = {**path, "SSSF_ADW_ID": ""}
    _, _, done = run_script(tmp_path / "r", flags=("--tag",), extra_env=env)
    assert done.returncode == 0, done.stderr
    assert not log.exists()


def test_tag_failure_matches_print_with_empty_stdout(tmp_path):
    outside = tmp_path / "outside"
    _, _, printed = run_script(tmp_path / "a", str(outside))
    _, _, done = run_script(tmp_path / "b", str(outside), flags=("--tag",))
    assert done.returncode == printed.returncode == 2
    assert done.stdout == "" and "share no folder below the home folder" in done.stderr


def test_tag_with_print_is_a_usage_error(tmp_path):
    _, _, done = run_script(tmp_path, flags=("--tag", "--print"))
    assert done.returncode == 2 and done.stdout == ""
    assert "usage:" in done.stderr and "not allowed with" in done.stderr

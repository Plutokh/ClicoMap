"""Restore the optional research datasets published with an earlier release."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def artifact_path(root, name):
    relative = PurePosixPath(name)
    target = (root / relative).resolve()
    if relative.parts[:1] != ("data",) or not target.is_relative_to(root / "data"):
        raise ValueError(f"Invalid data path: {name}")
    return target


def verify(path, artifact):
    with path.open("rb") as stream:
        if path.stat().st_size != artifact["size_bytes"]:
            raise ValueError("file size differs from the release manifest")
        if hashlib.file_digest(stream, "sha256").hexdigest() != artifact["sha256"]:
            raise ValueError("SHA-256 differs from the release manifest")


def restore(target, artifact, registry, local_git):
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with temporary.open("wb") as stream:
            if local_git:
                revision = f"{registry['commit']}:{artifact['path']}"
                subprocess.run(["git", "show", revision], cwd=ROOT, stdout=stream, check=True)
            else:
                location = quote(artifact["path"], safe="/")
                url = f"https://raw.githubusercontent.com/{registry['repository']}/{registry['commit']}/{location}"
                with urlopen(url, timeout=60) as source:
                    shutil.copyfileobj(source, stream)
        verify(temporary, artifact)
        try:
            # Publish the verified file atomically without replacing a concurrent download.
            if os.name == "nt":
                temporary.rename(target)
            else:
                target.hardlink_to(temporary)
        except FileExistsError:
            verify(target, artifact)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    registry = json.loads((ROOT / "data/external_artifacts.json").read_text(encoding="utf-8"))
    groups = sorted({item["group"] for item in registry["artifacts"]})
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=groups, help="Restore only this group. Defaults to all.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="List the selected artifacts and sizes.")
    mode.add_argument("--check", action="store_true", help="Validate local files without downloading.")
    parser.add_argument("--offline", action="store_true", help="Use locally available Git history only.")
    args = parser.parse_args()
    selected = [item for item in registry["artifacts"] if args.group in (None, item["group"])]

    if args.list:
        for item in selected:
            print(f"{item['group']:18} {item['size_bytes']:12,} B  {item['path']}")
        return 0

    has_local_commit = False
    if not args.check and shutil.which("git"):
        has_local_commit = subprocess.run(
            ["git", "cat-file", "-e", f"{registry['commit']}^{{commit}}"],
            cwd=ROOT, capture_output=True, check=False,
        ).returncode == 0

    failed = 0
    for item in selected:
        try:
            target = artifact_path(ROOT, item["path"])
            if target.exists() or args.check:
                verify(target, item)
            elif args.offline and not has_local_commit:
                raise FileNotFoundError("release commit is missing from local Git history")
            else:
                restore(target, item, registry, has_local_commit)
            print(f"OK       {item['path']}")
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            failed += 1
            print(f"FAILED   {item['path']}: {error}")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())

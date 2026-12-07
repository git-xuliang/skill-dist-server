# -*- coding: utf-8 -*-
"""Reader: pull the latest skills from a distribution server (read-only, tool-agnostic).

Steps:
  1. GET /manifest.json
  2. Compare with local .manifest.json; download only changed skills
  3. Verify SHA256
  4. Unpack into --target (a plain folder any agent can read)
  5. Save the manifest locally for next incremental run

Idempotent; standard library only.

Usage:
  python pull.py --server http://<host>:8000 --target <skills-dir>
  python pull.py --server http://<host>:8000 --target <skills-dir> --only <skill-name>
  python pull.py --server http://<host>:8000 --target <skills-dir> --all
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
import urllib.request
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def download(url: str, dst: Path) -> None:
    with urllib.request.urlopen(url, timeout=300) as r, dst.open("wb") as f:
        shutil.copyfileobj(r, f)


def unpack_into(pkg: Path, stage: Path, names=None) -> None:
    """Unpack a zip into stage; names limits which top-level dirs are extracted."""
    with zipfile.ZipFile(pkg) as zf:
        members = zf.infolist()
        if names is not None:
            wanted = set(names)
            members = [m for m in members if m.filename.split("/", 1)[0] in wanted]
        zf.extractall(stage, members=members)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--target", required=True, help="Extraction target directory (skills root)")
    ap.add_argument("--only", default=None, help="Only pull named skills (comma-separated)")
    ap.add_argument("--all", action="store_true", help="Force download of the all-package")
    args = ap.parse_args()

    server = args.server.rstrip("/")
    target = Path(args.target)
    target.mkdir(parents=True, exist_ok=True)
    local_manifest_path = target / ".manifest.json"

    print("Fetching remote manifest ...")
    remote = get_json(f"{server}/manifest.json")
    local = {}
    if local_manifest_path.exists():
        try:
            local = json.loads(local_manifest_path.read_text(encoding="utf-8"))
        except Exception:
            local = {}

    new_skills = remote.get("skills", {})
    old_skills = local.get("skills", {})

    if args.only:
        names = [n.strip() for n in args.only.split(",") if n.strip()]
        bad = [n for n in names if n not in new_skills]
        if bad:
            print(f"[error] skills not on server: {', '.join(bad)}")
            return 1
    else:
        names = list(new_skills)

    changed = [n for n in names
               if old_skills.get(n, {}).get("sha256") != new_skills[n].get("sha256")]
    if not changed and not args.all:
        print(f"Already up to date (version {remote.get('version')}).")
        return 0

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        if args.all and remote.get("all"):
            info = remote["all"]
            pkg = tmp / info["archive"]
            print("Downloading all-package ...")
            download(f"{server}/files/{info['archive']}", pkg)
            if sha256(pkg) != info.get("sha256"):
                print("[error] all-package SHA256 mismatch")
                return 1
            unpack_into(pkg, tmp / "u_all")
            unpack_dir = tmp / "u_all"
            pulled = info.get("count", len(new_skills))
        else:
            if not changed:
                print(f"Already up to date (version {remote.get('version')}).")
                return 0
            print(f"Updating {len(changed)} skills: {', '.join(changed)}")
            unpack_dir = tmp / "u_one"
            for name in changed:
                meta = new_skills[name]
                pkg = tmp / meta["archive"]
                print(f"  downloading {name} ...")
                download(f"{server}/files/{meta['archive']}", pkg)
                digest = sha256(pkg)
                if digest != meta.get("sha256"):
                    print(f"  [error] {name} SHA256 mismatch. expected {meta.get('sha256')}, got {digest}")
                    return 1
                unpack_into(pkg, unpack_dir, names=[name])
            pulled = len(changed)

        for item in unpack_dir.iterdir():
            if not item.is_dir():
                continue
            dst = target / item.name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.move(str(item), str(dst))
            print(f"  [done] {item.name} -> {dst}")

    local_manifest_path.write_text(
        json.dumps(remote, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Done (version {remote.get('version')}), {pulled} skills.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

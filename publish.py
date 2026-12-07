# -*- coding: utf-8 -*-
"""Publish local skills to a skill-dist-server (the only writer).

Standard library only. Steps:
  1. Copy the selected skills from the local skills directory into a staging dir
  2. Exclude updated.txt / logs / __pycache__ / *.pyc
  3. Read updated.txt (not packaged) and record its timestamp in the manifest
  4. Extract a one-line description from each SKILL.md
  5. Build one ZIP per skill plus one all-<stamp>.zip, compute SHA256 for each
  6. Generate manifest.json (description / updatedAt / size / file count)
  7. PUT them to the server and commit

Usage:
  python publish.py --server http://<host>:8000 --token <publish-token>

Options:
  --source       Local skills directory (default: ~/.agents/skills)
  --skills       Comma-separated skill names to publish (default: auto-discover)
  --exclude      Comma-separated skill names to skip
  --out          Local staging directory (default: ./.dist next to this script)
  --sanitize-paths  Replace local absolute paths in text files with placeholders

The publish token is passed on the command line so it is never stored in code.
Prefer reading it from an environment variable in your shell history, e.g.:
  python publish.py --server http://<host>:8000 --token "$PUBLISH_TOKEN"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SOURCE = Path.home() / ".agents" / "skills"

EXCLUDE_DIRS = {"logs", "__pycache__", ".git"}
EXCLUDE_FILES = {"updated.txt"}
EXCLUDE_SUFFIX = (".pyc",)
TEXT_SUFFIX = (".md", ".txt", ".py", ".js", ".mjs", ".json", ".yaml", ".yml", ".conf")


def sanitize_text(text: str) -> str:
    """Replace maintainer-specific absolute paths with neutral placeholders."""
    text = re.sub(r"C:\\Users\\[^\\\s`\"'，。]+", "<USER_HOME>", text, flags=re.I)
    text = re.sub(r"/home/[^/\s`\"'，。]+", "<USER_HOME>", text)
    text = re.sub(r"[A-Za-z]:\\Git\\[^\\\s`\"'，。]+", "<BACKUP_DIR>", text, flags=re.I)
    return text


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def skill_updated_at(skill_dir: Path) -> str:
    """Read the timestamp from updated.txt; the file itself is not packaged."""
    f = skill_dir / "updated.txt"
    if not f.exists():
        return ""
    try:
        line = f.read_text(encoding="utf-8-sig").strip().splitlines()[0].strip()
        return line.lstrip("\ufeff").strip()
    except Exception:
        return ""


def skill_description(skill_dir: Path) -> str:
    """Extract the description from SKILL.md frontmatter."""
    p = skill_dir / "SKILL.md"
    if not p.exists():
        return "（无简介）"
    try:
        text = p.read_text(encoding="utf-8")
    except Exception:
        return "（无法读取简介）"
    m = re.search(r"^description:\s*>\-\s*\n((?:[ \t]+.*\n?)+)", text, re.M)
    desc = ""
    if m:
        desc = " ".join(line.strip() for line in m.group(1).splitlines())
    else:
        m = re.search(r"^description:\s*(.+)$", text, re.M)
        if m:
            desc = m.group(1).strip()
    # Cut off trigger-word instructions; keep the real description only.
    cut = re.split(r"\bUse when\b|\bTo refresh\b|\b更新本地副本\b", desc, maxsplit=1)[0]
    cut = re.sub(r"\s+", " ", cut).strip(" >-")
    return cut[:160] if cut else "（无简介）"


def copy_skill(src: Path, dst: Path, do_sanitize: bool = False) -> int:
    count = 0
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if item.is_file():
            if item.name in EXCLUDE_FILES or item.name.endswith(EXCLUDE_SUFFIX):
                continue
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if do_sanitize and item.name.lower().endswith(TEXT_SUFFIX):
                try:
                    text = item.read_text(encoding="utf-8")
                    target.write_text(sanitize_text(text), encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    shutil.copy2(item, target)
            else:
                shutil.copy2(item, target)
            count += 1
    return count


def zip_tree(root: Path, out: Path, arcname: str) -> None:
    """Zip root/ into out, with all entries prefixed by arcname/."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(root.rglob("*")):
            if item.is_file():
                rel = item.relative_to(root).as_posix()
                zf.write(item, f"{arcname}/{rel}")


def http_put(url: str, token: str, data: bytes) -> None:
    req = urllib.request.Request(url, data=data, method="PUT",
                                 headers={"X-Publish-Token": token,
                                          "Content-Type": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=120) as r:
        if r.status not in (200, 201):
            raise RuntimeError(f"PUT {url} -> HTTP {r.status}")


def http_post(url: str, token: str) -> None:
    req = urllib.request.Request(url, data=b"", method="POST",
                                 headers={"X-Publish-Token": token})
    with urllib.request.urlopen(req, timeout=60) as r:
        if r.status != 200:
            raise RuntimeError(f"POST {url} -> HTTP {r.status}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--source", default=str(DEFAULT_SOURCE))
    ap.add_argument("--skills", default="", help="Comma-separated skill names (default: all dirs in --source)")
    ap.add_argument("--exclude", default="", help="Comma-separated skill names to skip")
    ap.add_argument("--out", default=str(HERE / ".dist"))
    ap.add_argument("--sanitize-paths", action="store_true",
                    help="Replace local absolute paths in packaged text files")
    args = ap.parse_args()

    server = args.server.rstrip("/")
    source = Path(args.source)
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    files_dir = out / "files"
    files_dir.mkdir(parents=True)
    stage_root = out / "stage"
    stage_root.mkdir()

    exclude = {n.strip() for n in args.exclude.split(",") if n.strip()}
    if args.skills.strip():
        names = [n.strip() for n in args.skills.split(",") if n.strip()]
    else:
        names = sorted(p.name for p in source.iterdir()
                       if p.is_dir() and (p / "SKILL.md").exists()) if source.is_dir() else []
    names = [n for n in names if n not in exclude]

    version = datetime.now().astimezone().isoformat(timespec="seconds")
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    manifest = {"version": version, "generatedAt": version, "skills": {}}
    packaged = []
    for name in names:
        src = source / name
        if not src.is_dir():
            print(f"[skip] source dir not found: {name}")
            continue
        stage = stage_root / name
        stage.mkdir(parents=True, exist_ok=True)
        nfiles = copy_skill(src, stage, args.sanitize_paths)
        archive_name = f"{name}-{stamp}.zip"
        archive = files_dir / archive_name
        zip_tree(stage, archive, name)
        digest = sha256(archive)
        manifest["skills"][name] = {
            "description": skill_description(src),
            "updatedAt": skill_updated_at(src),
            "archive": archive_name,
            "sha256": digest,
            "size": archive.stat().st_size,
            "files": nfiles,
        }
        packaged.append((archive_name, archive))
        print(f"[pack] {name}: {nfiles} files, {archive.stat().st_size} bytes")

    if not manifest["skills"]:
        print("No skills packaged, aborting.")
        return 1

    all_archive = files_dir / f"all-{stamp}.zip"
    with zipfile.ZipFile(all_archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in sorted(manifest["skills"]):
            root = stage_root / name
            for item in sorted(root.rglob("*")):
                if item.is_file():
                    rel = item.relative_to(root).as_posix()
                    zf.write(item, f"{name}/{rel}")
    manifest["all"] = {
        "archive": all_archive.name,
        "sha256": sha256(all_archive),
        "size": all_archive.stat().st_size,
        "count": len(manifest["skills"]),
    }
    packaged.append((all_archive.name, all_archive))
    print(f"[pack] ALL: {manifest['all']['count']} skills, {all_archive.stat().st_size} bytes")

    print(f"Uploading {len(packaged)} archives to {server} ...")
    for archive_name, archive in packaged:
        http_put(f"{server}/publish/file/{archive_name}", args.token, archive.read_bytes())
    http_put(f"{server}/publish/manifest", args.token,
             json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
    http_post(f"{server}/publish/commit", args.token)
    print(f"Published version {version}, {len(manifest['skills'])} skills + all-package.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

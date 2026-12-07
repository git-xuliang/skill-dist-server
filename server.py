# -*- coding: utf-8 -*-
"""Skill distribution server: zero dependencies, standard library only.

Routes:
  GET  /                    Read-only web page: skill list / description / downloads
  GET  /manifest.json       Public read-only manifest (version catalog)
  GET  /files/<name>        Public read-only skill package download
  GET  /pull.py             Public read-only reader script download
  PUT  /publish/file/<name> Upload a package (needs X-Publish-Token)
  PUT  /publish/manifest    Stage a new manifest to a temp file (needs token)
  POST /publish/commit      Atomically switch to the staged manifest (needs token)

All write operations need the token; GET is always read-only, so readers cannot
change server content. The manifest is staged as .manifest.next and swapped
atomically on commit.

Usage: PUBLISH_TOKEN=<strong-random-string> python server.py --port 8000 --data ./data
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path("./data")
TOKEN = ""
SCRIPT_DIR = Path(__file__).resolve().parent  # serves pull.py from next to server.py


def size_human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def render_page(manifest: dict, base_url: str = "", prefix: str = "") -> bytes:
    """prefix is a reverse-proxy mount path (e.g. /skills) for page links."""
    skills = manifest.get("skills", {})
    allinfo = manifest.get("all", {})
    version = manifest.get("version", "unknown")

    def fmt_updated(value: str) -> str:
        if not value:
            return "—"
        try:
            return datetime.fromisoformat(value).strftime("%Y-%m-%d")
        except Exception:
            return html.escape(value[:10])

    rows = []
    for name, m in sorted(skills.items()):
        desc = html.escape(m.get("description", ""))
        rows.append(
            "<tr>"
            f"<td><b>{html.escape(name)}</b><br><span class='meta'>{m.get('files','?')} files</span></td>"
            f"<td>{desc}</td>"
            f"<td class='meta'>{fmt_updated(m.get('updatedAt', ''))}</td>"
            f"<td class='meta'>{size_human(m.get('size', 0))}</td>"
            f"<td><a class='btn' href='{prefix}/files/{html.escape(m.get('archive',''))}'>Download</a></td>"
            "</tr>"
        )
    all_link = (f"<a class='btn big' href='{prefix}/files/{html.escape(allinfo.get('archive',''))}'>"
                "Download all</a>") if allinfo else ""
    site = html.escape(f"{base_url.rstrip('/')}{prefix}/" if base_url else "<this page>")
    pull_url = f"{base_url.rstrip('/')}{prefix}/pull.py" if base_url else "<this page>/pull.py"
    server_url = f"{base_url.rstrip('/')}{prefix}" if base_url else "http://<host>/skills"
    example = html.escape(
        f"Import all skills from this distribution site into my local skills directory: {site}\n"
        f"Download the reader script {pull_url}, run it to read the manifest, "
        f"then download and place the skill packages into the local skills directory."
    )
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Skill Distribution</title>
<style>
 body{{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;margin:0;background:#f5f6f8;color:#222}}
 .wrap{{width:96%;box-sizing:border-box;margin:0 auto;padding:28px 32px}}
 h1{{font-size:24px;margin:0 0 6px}}
 .sub{{color:#666;font-size:14px;margin-bottom:20px}}
 .card{{background:#fff;border:1px solid #e3e5e9;border-radius:10px;padding:18px 20px;margin-bottom:18px}}
 table{{width:100%;border-collapse:collapse;font-size:14px}}
 th,td{{text-align:left;padding:10px 8px;border-bottom:1px solid #eee;vertical-align:top}}
 th{{color:#555;font-size:13px}}
 .meta{{color:#888;font-size:12px}}
 .btn{{display:inline-block;background:#2563eb;color:#fff;text-decoration:none;padding:6px 14px;border-radius:6px;font-size:13px}}
 .btn:hover{{background:#1d4ed8}}
 .btn.big{{background:#16a34a;font-size:15px;padding:10px 20px;display:inline-block;margin-top:6px}}
 code{{background:#eef0f3;padding:2px 6px;border-radius:4px;font-size:13px}}
 pre{{background:#1e1e1e;color:#d4d4d4;padding:14px;border-radius:8px;overflow:auto;font-size:13px}}
</style></head><body><div class="wrap">
<h1>Skill Distribution</h1>
<div class="sub">Version: <code>{html.escape(version)}</code> · {len(skills)} skills · read-only (no uploads here)</div>
<div class="card">
 <b>Get everything at once</b><br>{all_link}
</div>
<div class="card">
 <table><thead><tr><th style="width:210px">Skill</th><th>Description</th><th style="width:120px">Updated</th><th style="width:90px">Size</th><th style="width:80px">Action</th></tr></thead>
 <tbody>{''.join(rows)}</tbody></table>
</div>
<div class="card">
 <b>Pull with script (incremental, safe to re-run)</b>　<a class='btn' href='{prefix}/pull.py'>Download pull.py</a>
 <pre>python pull.py --server {html.escape(server_url)} --target &lt;your-skills-dir&gt;</pre>
 <b>Pull a single skill</b>
 <pre>python pull.py --server {html.escape(server_url)} --target &lt;your-skills-dir&gt; --only &lt;skill-name&gt;</pre>
 <span class="meta">The script verifies SHA256 and downloads only changed packages; use ~/.agents/skills as target for DSH, or the appropriate directory for other agents.</span>
 <hr style="border:0;border-top:1px solid #eee;margin:16px 0">
 <b>Or ask your AI assistant to import</b><span class="meta">　Just give it this page URL, e.g.:</span>
 <pre>{example}</pre>
</div>
</div></body></html>"""
    return doc.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "SkillDist/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code: int, body: bytes = b"", ctype: str = "application/octet-stream",
              download_name: str = ""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if download_name:
            safe = download_name.replace('"', "").replace("\r", "").replace("\n", "")
            self.send_header("Content-Disposition", f'attachment; filename="{safe}"')
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _manifest(self) -> dict:
        f = DATA / "manifest.json"
        if not f.exists():
            return {}
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _auth(self) -> bool:
        return self.headers.get("X-Publish-Token", "") == TOKEN

    def _prune_old_files(self) -> None:
        """After commit, delete archives no longer referenced by the manifest."""
        manifest = self._manifest()
        keep = set()
        for meta in manifest.get("skills", {}).values():
            name = meta.get("archive")
            if name:
                keep.add(name)
        allinfo = manifest.get("all") or {}
        if allinfo.get("archive"):
            keep.add(allinfo["archive"])
        files_dir = DATA / "files"
        if not files_dir.is_dir():
            return
        removed = 0
        for f in files_dir.iterdir():
            if not f.is_file() or not (f.name.endswith(".zip") or f.name.endswith(".gz")):
                continue
            if f.name not in keep:
                try:
                    f.unlink()
                    removed += 1
                except Exception:
                    pass
        if removed:
            log = DATA / "prune.log"
            with log.open("a", encoding="utf-8") as h:
                h.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S") + f" removed {removed} old archives\n")
            print(f"[prune] removed {removed} old archives", file=sys.stderr)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/" or path == "/index.html":
            host = self.headers.get("Host", "")
            prefix = self.headers.get("X-Forwarded-Prefix", "").rstrip("/")
            base = f"http://{host}/" if host else ""
            return self._send(200, render_page(self._manifest(), base, prefix), "text/html; charset=utf-8")
        if path == "/manifest.json":
            f = DATA / "manifest.json"
            if not f.exists():
                return self._send(404, b"no manifest yet", "text/plain; charset=utf-8")
            return self._send(200, f.read_bytes(), "application/json; charset=utf-8")
        if path.startswith("/files/"):
            name = path[len("/files/"):]
            if "/" in name or ".." in name:
                return self._send(400, b"bad name", "text/plain")
            f = DATA / "files" / name
            if not f.exists():
                return self._send(404, b"not found", "text/plain")
            return self._send(200, f.read_bytes())
        if path == "/pull.py":
            f = SCRIPT_DIR / "pull.py"
            if not f.exists():
                return self._send(404, b"pull.py not found on server", "text/plain")
            return self._send(200, f.read_bytes(), "application/octet-stream",
                              download_name="pull.py")
        if path == "/health":
            return self._send(200, b"ok", "text/plain")
        return self._send(404, b"not found", "text/plain")

    def _read_body(self) -> bytes:
        n = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(n)

    def do_PUT(self):
        if not self._auth():
            return self._send(403, b"forbidden", "text/plain")
        path = self.path.split("?", 1)[0]
        body = self._read_body()
        if path.startswith("/publish/file/"):
            name = path[len("/publish/file/"):]
            if "/" in name or ".." in name:
                return self._send(400, b"bad name", "text/plain")
            d = DATA / "files"
            d.mkdir(parents=True, exist_ok=True)
            (d / name).write_bytes(body)
            return self._send(201, b"ok", "text/plain")
        if path == "/publish/manifest":
            (DATA / ".manifest.next").write_bytes(body)
            return self._send(200, b"ok", "text/plain")
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if not self._auth():
            return self._send(403, b"forbidden", "text/plain")
        path = self.path.split("?", 1)[0]
        if path == "/publish/commit":
            nxt = DATA / ".manifest.next"
            if not nxt.exists():
                return self._send(400, b"no staged manifest", "text/plain")
            os.replace(str(nxt), str(DATA / "manifest.json"))
            self._prune_old_files()
            return self._send(200, b"ok", "text/plain")
        return self._send(404, b"not found", "text/plain")


def main() -> int:
    global DATA, TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--data", default=str(DATA))
    args = ap.parse_args()
    tok = os.environ.get("PUBLISH_TOKEN", "")
    if not tok:
        print("Error: set the PUBLISH_TOKEN environment variable first", file=sys.stderr)
        return 1
    TOKEN = tok
    DATA = Path(args.data)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "files").mkdir(exist_ok=True)
    print(f"Server listening on :{args.port}  data={DATA}", file=sys.stderr)
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

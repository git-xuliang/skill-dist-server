# skill-dist-server

A tiny skill distribution station: **you alone hold the write token; colleagues read/pull only.** Three Python scripts, standard library only, no third-party packages.

Companion client: [dsh-intranet-skill-hub](https://gitee.com/git_xuliang/dsh-intranet-skill-hub) — a DeepSeek Harness (DSH) plugin that adds a settings page for browsing / installing / updating / uninstalling / downloading skills from a skill-dist-server.

## Roles

| File | Run by | Purpose |
|---|---|---|
| `server.py` | the host machine | Static file server + read-only web page; GET open, writes need a token |
| `publish.py` | you (publisher) | Package skills + SHA256 + upload; reads `updated.txt` for the manifest timestamp |
| `pull.py` | colleagues (readers) | Fetch manifest + verify SHA256 + incremental unpack into any directory |
| `skilldist.service` | the host machine | Example `systemd --user` unit template |

SKILL.md files are **not** included in this repository — this is the distribution mechanism, not a skill library. Each reader deploys their own skills directory.

## Design

- **Write access is yours only**: every PUT/POST needs `X-Publish-Token` (read from the `PUBLISH_TOKEN` env var on the server, never hardcoded); GET is always read-only.
- **Privacy**: packages exclude `updated.txt`, `logs/`, `__pycache__/`, and `*.pyc`. Use `--sanitize-paths` on `publish.py` to replace local absolute paths in packaged text files. Keep secrets in non-distributed files.
- **Integrity**: every package carries a SHA256; readers verify before unpacking. The manifest is staged as `.manifest.next` and swapped atomically on commit.
- **Auto-prune**: after commit, the server deletes archives no longer referenced by the manifest (logged to `prune.log`).
- **Incremental**: readers compare the local manifest and download only changed packages; safe to run repeatedly.
- **Tool-agnostic**: readers unpack into `--target`, so DSH, Cursor, or any other agent can consume the skills.

## 1. Server (host machine)

Python 3 required. Generate a strong token and start the server:

```bash
export PUBLISH_TOKEN='a-long-random-secret'
python server.py --port 8000 --data ./data
```

- `/manifest.json` and `/files/*` are anonymously readable; write endpoints require `X-Publish-Token`.
- Optional nginx reverse proxy under `/skills/`: see `proxies/skills.conf` + `proxy-routes.conf`. The page's download links follow `X-Forwarded-Prefix` automatically; readers then use `--server http://<host>/skills`.
- Restrict exposure to your intranet.

## 2. Publisher (you)

```bash
python publish.py --server http://<host>:8000 --token "$PUBLISH_TOKEN"
```

By default it packages every directory under `--source` (default `~/.agents/skills`) that contains a `SKILL.md`. Select explicitly with:

```bash
python publish.py --server http://<host>:8000 --token "$PUBLISH_TOKEN" \
  --source /path/to/skills --skills skill-a,skill-b --exclude skill-c \
  --sanitize-paths
```

`updated.txt` in each skill (first line, if present) is recorded as its display timestamp but is never packaged. Descriptions come from each `SKILL.md` frontmatter.

## 3. Readers (colleagues)

```bash
python pull.py --server http://<host>:8000 --target <your-skills-dir>
python pull.py --server http://<host>:8000 --target <your-skills-dir> --only skill-a
python pull.py --server http://<host>:8000 --target <your-skills-dir> --all
```

- First run downloads everything; later runs fetch only changed packages.
- A `.manifest.json` appears in the target directory — leave it in place.
- Failed SHA256 verification aborts the unpack, so a corrupt package is never installed.

## Web page

The server root `/` is a read-only page showing the current version, skill count, per-skill name / description / last-updated / size / download button, a "Download all" button, and ready-to-copy pull commands. Content is generated from the manifest on every publish; nobody can upload from the page.

## systemd --user (example)

`skilldist.service` is a template — edit the paths to your install location, put it in `~/.config/systemd/user/`, then:

```bash
systemctl --user enable --now skilldist
```

Keep the token in an environment file referenced by `EnvironmentFile=` (mode 600) or in the service's environment — never in the repository.

## Security notes

- Keep `PUBLISH_TOKEN` only on the publisher machine and the server; readers only need the server URL.
- Device-vendor default passwords that appear in public knowledge-base content are normal reference data, not leaked secrets.
- This tool deliberately does not encrypt traffic. Use it behind an intranet nginx/HTTPS if confidentiality matters.

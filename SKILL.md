---
name: skill-dist-server
description: >-
  搭建和管理一个内网 skill 分发站：你独占发布权，同事通过网页查看 skill 列表/简介/最后更新时间并单独或全部下载，
  也可用脚本增量拉取。包含发布、网页服务、读者脚本三端，仅依赖 Python 标准库。
  Use when the user mentions skill 分发站、分发 skill 给同事、skill 网页、让别人下载 skill、skill-dist、发布 skill、搭建 skill 服务器。
---

# Skill 分发站

把本机制作/更新的自定义 skill 分发给内网同事：**你独占写权限，同事只读拉取**。三个脚本，仅依赖 Python 标准库。

## 角色与文件

| 文件 | 谁运行 | 作用 |
|---|---|---|
| `server.py` | 小主机 | 静态文件服务 + 只读网页；GET 开放，写操作需 token |
| `publish.py` | 你（本机） | 打包 + 算 SHA256 + 上传；读 `updated.txt` 写入 manifest 供网页显示更新时间 |
| `pull.py` | 同事 | 拉 manifest + 校验 SHA256 + 增量解压到指定目录 |
| `skilldist.service` | 小主机 | systemd --user 单元模板 |

## 设计要点

- **写权限只在你手里**：PUT/POST 要 `X-Publish-Token`（从环境变量 `PUBLISH_TOKEN` 读，不写死在代码里）；GET 永远只读。
- **不泄露隐私**：发布包排除 `updated.txt`、`logs/`、`__pycache__/`、`*.pyc`；可用 `--sanitize-paths` 把文本里的本机绝对路径替换为占位符；私有仓库地址、账号、密码只放在不分发的入口 skill 里。
- **完整性**：每个包带 SHA256，读者校验后才解压；manifest 先传临时文件、commit 时原子切换。
- **自动清理**：commit 后服务端删除 `files/` 里不再被 manifest 引用的旧包，始终只留当前版本。
- **增量**：读者对比本地 manifest，只下载变化的包，可反复运行。
- **工具无关**：读者脚本解压到 `--target` 指定目录，DSH / Cursor / 其它 agent 都能用。

## 三步落地

1. 小主机（Ubuntu，Python 3）：
   ```
   export PUBLISH_TOKEN='强随机串'
   python server.py --port 8000 --data ./data
   ```
   建议用 `skilldist.service`（改成实际路径），`systemctl --user enable --now`。
2. 你（发布）：
   ```
   python publish.py --server http://<主机>:8000 --token "$PUBLISH_TOKEN"
   ```
   默认打包 `--source`（默认 `~/.agents/skills`）下所有含 SKILL.md 的目录；用 `--skills` / `--exclude` 精确控制，用 `--sanitize-paths` 脱敏本机路径。
3. 同事（拉取）：
   ```
   python pull.py --server http://<主机>:8000 --target <skills目录>
   python pull.py --server http://<主机>:8000 --target <skills目录> --only <skill名>
   python pull.py --server http://<主机>:8000 --target <skills目录> --all
   ```

## 网页

根路径 `/` 是只读网页：skill 列表、简介（SKILL.md 的 description）、最后更新日期（`updated.txt`）、大小、单独下载、下载全部、脚本命令示例。内容由 manifest 实时生成，每次发布后自动更新。

可用 nginx 反向代理挂到 `/skills/`：`proxies/skills.conf` 里只有一个 `location` 块，由 `proxy-routes.conf` 通过 `include /etc/nginx/conf.d/proxies/*.conf;` 加载。页面链接会通过 `X-Forwarded-Prefix` 自动带前缀，读者脚本用 `--server http://<主机>/skills`。

## 配套 DSH 插件

[dsh-intranet-skill-hub](https://gitee.com/git_xuliang/dsh-intranet-skill-hub) 是配套 DSH 插件：在设置页里浏览清单、安装/更新/卸载/下载指定 skill，接口协议与本项目的 HTTP API 完全一致。

详细部署说明见 [README.md](README.md)。

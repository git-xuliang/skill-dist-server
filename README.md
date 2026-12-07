# skill-dist-server

一个轻量的内网 skill 分发站：**你独占发布权，同事只读拉取**。三个 Python 脚本，仅依赖标准库，无需第三方包。

配套客户端：[dsh-intranet-skill-hub](https://gitee.com/git_xuliang/dsh-intranet-skill-hub)（[GitHub 镜像](https://github.com/git-xuliang/dsh-intranet-skill-hub)）——一个 DeepSeek Harness（DSH）插件，在设置页里浏览清单、安装 / 更新 / 卸载 / 下载指定 skill，接口协议与本项目完全一致。

## 角色与文件

| 文件 | 谁运行 | 作用 |
|---|---|---|
| `server.py` | 小主机 | 静态文件服务 + 只读网页；GET 开放，写操作需 token |
| `publish.py` | 你（发布端） | 打包 + 算 SHA256 + 上传；读 `updated.txt` 写入 manifest 供网页显示更新时间 |
| `pull.py` | 同事（读者端） | 拉 manifest + 校验 SHA256 + 增量解压到指定目录 |
| `skilldist.service` | 小主机 | systemd --user 单元模板 |

本仓库**不包含任何 skill 文件**——这里是分发机制，不是 skill 库。每个读者自己部署 skills 目录。

## 设计要点

- **写权限只在你手里**：所有 PUT/POST 都要 `X-Publish-Token`（服务端从环境变量 `PUBLISH_TOKEN` 读取，不写死在代码里）；GET 永远只读，读者无法更改服务器内容。
- **不泄露隐私**：发布包排除 `updated.txt`、`logs/`、`__pycache__/`、`*.pyc`；可用 `publish.py --sanitize-paths` 把文本里的本机绝对路径替换为占位符；敏感信息只放在不分发的入口文件里。
- **完整性**：每个包带 SHA256，读者校验后才解压；manifest 先传临时文件 `.manifest.next`，commit 时原子切换，读者不会读到半个版本。
- **自动清理**：每次 commit 后服务端删除 `files/` 里不再被 manifest 引用的旧包（记到 `prune.log`），始终只保留当前版本。
- **增量**：读者对比本地 manifest，只下载校验和变化的 skill，可反复运行。
- **工具无关**：读者脚本解压到 `--target` 目录，DSH、Cursor 或其它 agent 都能消费。

## 一、服务端（小主机）

需要 Python 3。生成一个强 token 并启动：

```bash
export PUBLISH_TOKEN='换成一个长随机串'
python server.py --port 8000 --data ./data
```

- `/manifest.json`、`/files/*` 匿名可读；写接口需要 `X-Publish-Token`。
- 可选 nginx 反向代理挂到 `/skills/`：见 `proxies/skills.conf` 与 `proxy-routes.conf`。页面里的下载链接会通过 `X-Forwarded-Prefix` 自动带前缀，读者脚本相应使用 `--server http://<主机>/skills`。
- 建议只在内网暴露。

## 二、发布端（你）

```bash
python publish.py --server http://<主机>:8000 --token "$PUBLISH_TOKEN"
```

默认把 `--source`（默认 `~/.agents/skills`）下所有含 `SKILL.md` 的目录打包。用以下参数精确控制：

```bash
python publish.py --server http://<主机>:8000 --token "$PUBLISH_TOKEN" \
  --source /path/to/skills --skills skill-a,skill-b --exclude skill-c \
  --sanitize-paths
```

每个 skill 里的 `updated.txt`（若存在）取第一行作为展示时间，但**文件本身不打包**；简介取自 `SKILL.md` 的 frontmatter。

## 三、读者端（同事）

```bash
python pull.py --server http://<主机>:8000 --target <你的skills目录>
python pull.py --server http://<主机>:8000 --target <你的skills目录> --only skill-a
python pull.py --server http://<主机>:8000 --target <你的skills目录> --all
```

- 首次下载全部，之后只下变化的包。
- 目标目录里会出现一个 `.manifest.json` 记录当前版本，别删。
- SHA256 校验失败会中止解压，损坏的包不会被安装。

## 网页目录

服务端根路径 `/` 是一个只读网页：当前版本、skill 总数、每个 skill 的名称 / 简介 / 最后更新 / 大小 / 单独下载按钮、「下载全部」按钮，以及可直接复制的拉取命令。内容由 manifest 实时生成，每次发布后自动更新；任何人都不能从网页上传。

## systemd --user（示例）

`skilldist.service` 是模板——把里面的路径改成你的实际安装位置，放到 `~/.config/systemd/user/`，然后：

```bash
systemctl --user enable --now skilldist
```

把 token 放在服务引用的环境文件里（权限 600）或服务环境变量里——**绝不要提交到仓库**。

## 安全提醒

- `PUBLISH_TOKEN` 只存发布端和小主机；同事只需要 server 地址。
- 公开知识库里出现的设备厂商默认密码属正常参考资料，不是泄露的密钥。
- 本工具本身不加密传输；如需保密，请挂在内网 nginx / HTTPS 之后。

## 许可

MIT

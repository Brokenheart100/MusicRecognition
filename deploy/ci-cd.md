# GitHub Actions CI/CD（GHCR + 人工审批）

本仓库的发布链路：

1. 推送 `main` 后运行 CI（`.github/workflows/ci.yml`）。
2. CI 成功且事件是 `push` 到 `main` 时，触发 `.github/workflows/deploy.yml` 的 **build** job。
3. build 在 GitHub 托管的 amd64 runner 上构建 API、Worker、Web 三个镜像，推送到 GHCR，标签为 `sha-<完整提交 SHA>`。
4. **deploy** job 属于 `production` Environment；在 GitHub 上人工批准后，才通过 SSH 登录 2C2G 服务器执行拉取、重启和健康检查。
5. 部署成功后，服务器删除旧的本地应用镜像标签；GHCR 中的旧 `sha-` 标签保留，用于回滚。

CI 本身不构建 Docker 镜像；2C2G 服务器只负责运行，不负责编译。生产 Compose 文件是 [docker-compose.server.yaml](docker-compose.server.yaml)，显式项目名为 `musicrecognition`，避免误建新的数据卷。

## 一次性配置

以下配置需要有仓库管理员权限。

### 1. CI 修复与工作流

确认 `main` 上已有本目录的 CI/CD 改动。CI 的 frontend 步骤现在执行 `npm run test:unit`，不再调用不存在的 `test:layout`。

### 2. GitHub production Environment

在 GitHub 仓库：

1. **Settings → Environments → New environment**，名称填 `production`。
2. 在 **Deployment protection rules** 中启用 **Required reviewers**，至少选择你自己或第二位维护者。
3. 在 **Deployment branches and tags** 中限制为 **Selected branches**，只允许 `main`。
4. 保存。

这个 Environment 是 deploy job 的人工闸门；没有批准，SSH 和数据库迁移都不会发生。

### 3. Environment 变量

在 **Settings → Environments → production → Environment variables** 添加：

| 名称 | 值 |
| --- | --- |
| `DEPLOY_HOST` | `139.155.136.33` |
| `DEPLOY_USER` | `ubuntu` |
| `DEPLOY_PATH` | `/home/ubuntu/musicrecognition` |

也可以用 `gh`：

```powershell
gh variable set DEPLOY_HOST --env production --body "139.155.136.33"
gh variable set DEPLOY_USER --env production --body "ubuntu"
gh variable set DEPLOY_PATH --env production --body "/home/ubuntu/musicrecognition"
```

### 4. 部署专用 SSH 密钥

不要把现有的 `tencent_deploy.pem` 直接交给 Actions。生成一把只能用于部署的 ed25519 密钥：

```powershell
ssh-keygen -t ed25519 -C "github-actions-musicrecognition" -f "$HOME/.ssh/musicrecognition_ci" -N ""
```

把公钥追加到服务器 `ubuntu` 用户的 `authorized_keys`：

```powershell
Get-Content "$HOME/.ssh/musicrecognition_ci.pub" | ssh -i "$HOME/.ssh/tencent_deploy.pem" ubuntu@139.155.136.33 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

验证新密钥可以登录：

```powershell
ssh -i "$HOME/.ssh/musicrecognition_ci" -o BatchMode=yes ubuntu@139.155.136.33 "echo deploy-key-ok"
```

记录服务器主机密钥，作为 `DEPLOY_KNOWN_HOSTS`：

```powershell
ssh-keyscan -H 139.155.136.33 2>$null > "$HOME/.ssh/musicrecognition_known_hosts"
```

设置 Environment secrets：

```powershell
gh secret set DEPLOY_SSH_KEY --env production < "$HOME/.ssh/musicrecognition_ci"
gh secret set DEPLOY_KNOWN_HOSTS --env production < "$HOME/.ssh/musicrecognition_known_hosts"
```

### 5. GHCR 包可见性（重要）

首次 build 成功后，GHCR 默认可能创建**私有** package，服务器匿名拉取会得到 `unauthorized`。在 **批准 deploy 之前**：

1. 打开 GitHub 个人头像 → **Packages**。
2. 分别打开 `musicrecognition-api`、`musicrecognition-worker`、`musicrecognition-web`。
3. **Package settings → Danger Zone → Change visibility → Public**。

仓库是公开的，把这三个运行镜像设为 public 最简单，也不需要把 PAT 放到服务器。设置完成后再批准 deployment。

如果不希望公开镜像，改用私有包：创建 classic PAT（至少 `read:packages`），添加为 Environment secret `GHCR_READ_TOKEN`；默认用仓库所有者作为登录用户名，如 PAT 属于别的账号，再添加 Environment 变量 `GHCR_USER`。工作流会通过 SSH 在服务器执行 `docker login ghcr.io`；不要把 PAT 写进 `.env` 或仓库。

### 6. 服务器 `.env`

服务器已有 `/home/ubuntu/musicrecognition/.env`（权限 600）。新机器的模板见 [.env.server.example](.env.server.example)：复制后保留有效的 `RECOGNITION_POSTGRES_PASSWORD`，并追加 `REDIS_PASSWORD=<随机值>`（例如 `openssl rand -hex 24`，避免使用会破坏连接串的 `;`、`,`、`=`）；三个 `*_IMAGE` 仅用于手工运行，Actions 会用本次 `sha-` 标签覆盖。

已有服务器首次启用 Redis 前，也要先在 `.env` 追加 `REDIS_PASSWORD=<随机值>`。缺少该变量时 `docker-compose.server.yaml` 会直接报错，不会带空密码启动 Redis。Redis 只缓存可重建的已就绪修订，不持久化、不纳入备份与恢复。

保持 LF 换行。不要提交真实 `.env`。

## 触发与验证

### 自动触发

推送到 `main` 且 CI 通过后，Actions 会出现 **Deploy production**：

- **Build and publish images**：自动执行，约十几分钟（首次无缓存更久）。
- **Deploy to 2C2G server**：显示 **Review deployments**，批准后才执行。

审批前可以先打开该 run 的 build 摘要，确认三个镜像标签，并完成上面的 GHCR 可见性设置。

### 手工触发

```powershell
gh workflow run deploy.yml --ref main
```

它仍会构建当前 `main` 的镜像，并经过同一个 production 审批。

### 部署后检查

```powershell
curl.exe -fsS https://betweenstaves.site/health
ssh -i "$HOME/.ssh/tencent_deploy.pem" ubuntu@139.155.136.33 "cd /home/ubuntu/musicrecognition && docker compose --env-file .env -f docker-compose.server.yaml ps"
```

工作流自身会在服务器执行 `curl http://127.0.0.1:3080/health`，再从 GitHub runner 请求公网 HTTPS 健康端点。

## 回滚

每个构建都保留 `sha-<40 位 SHA>` 标签。回滚时在服务器上直接指定旧标签：

```bash
cd /home/ubuntu/musicrecognition
API_IMAGE=ghcr.io/brokenheart100/musicrecognition-api:sha-<旧SHA> \
WORKER_IMAGE=ghcr.io/brokenheart100/musicrecognition-worker:sha-<旧SHA> \
WEB_IMAGE=ghcr.io/brokenheart100/musicrecognition-web:sha-<旧SHA> \
IMAGE_PREFIX=ghcr.io/brokenheart100 \
IMAGE_TAG=sha-<旧SHA> \
bash remote-deploy.sh
```

如果包是私有的，先执行 `docker login ghcr.io`。旧的本地镜像标签会在成功部署后被清理，但 GHCR 中的标签仍在；回滚会重新拉取。

数据库迁移是单向的：API 启动时自动迁移。**批准一次可能包含迁移的 deploy 前**先用现有 [备份与恢复说明](../scripts/ops/README.md) 做备份，不要依赖镜像回滚恢复数据。

## 限制与后续

- **GHCR 在中国大陆可能慢或偶发失败**。C 方案选择了最少配置；如果拉取成为常态问题，再迁移 TCR 或给服务器配置镜像加速，而不是在 2C2G 上本机构建。
- **不启用 Aspire Dashboard**：该 Compose 为 2C2G 精简了 dashboard；需要遥测时另开端口/主机并重新评估内存。
- **ICP 与站点鉴权仍未解决**：当前 `https://betweenstaves.site` 可访问，但大陆节点对外提供网站涉及备案；站点仍没有登录/Basic Auth。CI/CD 不会自动补上这两项。
- **不要在服务器执行 `docker compose down -v` 或 `aspire destroy`**：可能删除持久卷。
- 服务器磁盘 40 GB，镜像清理只删除旧的应用标签；PostgreSQL 与 Caddy 日志仍需按运维文档轮转。

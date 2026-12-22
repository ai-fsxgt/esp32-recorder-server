# recorder-server

会议录音机后台。开发板（ESP32-P4 会议录音机）把录音上传到这里，后台自动转码并提交到 Poco 听记，生成会议纪要。会议结束时设备显示本场会议的二维码，参会人扫码并用钉钉登录后登记为接收人，纪要生成后通过钉钉工作通知推送给他们，同时出现在他们 Poco 听记的「与我共享」中。

设备接口契约以固件仓库的 `docs/upload-api.md` 为准，本服务按该文档实现。

## 架构

| 服务 | 作用 |
|---|---|
| `web` | Nginx：管理后台静态页面（`/admin/`），其余请求转发给 `api` |
| `api` | FastAPI：设备接口、扫码页、钉钉登录、管理后台接口；同时在后台处理会议（Ogg Opus 录音转 mp3 → 提交转写 → 查询进度 → 授权并推送钉钉通知），定期删除过期的原始录音 |
| `postgres` | 数据库 |
| `s3` | RustFS 对象存储（S3 协议），存放录音、日志、固件 |

`api` 不保存本地状态，可以多开：用 `API_WORKERS` 调进程数，也可以在其他服务器上再部署实例。每个进程都会领取会议任务，通过数据库 `FOR UPDATE SKIP LOCKED` 互不冲突；只想处理接口请求的实例设 `TASK_PULL_ENABLED=false`。

`api` 容器启动时自动执行数据库迁移，多个实例同时启动时通过 PostgreSQL advisory lock 排队，只会迁移一次。

### 会议处理流程

```
会议结束登记 ──▶ announced ──▶ 设备上传 Ogg ──▶ uploaded ──▶ processing（转码、提交）──▶ queued ──▶ transcribing ──▶ summarizing ──▶ completed
                                                                │ 失败：2、4、8、16 分钟后重试，共 5 次
                                                                ▼
                                                              failed（管理后台可手动重试）
```

- 会议结束时设备先调用登记接口拿到本场二维码（`/m/<code>`），再上传录音；没登记直接上传的会议同样会生成二维码。
- 转写服务通过 `app/transcriber/base.py` 的接口接入，目前实现是 Poco（`app/transcriber/poco.py`）。更换转写服务只需新增一个实现，设备和固件都不用改。
- 所有会议的听记都属于 Poco 上一个专用账号，按工号授权给接收人查看。

### 纪要推送

- **接收人**：扫过本场二维码的人，加上会议室常驻名单里的人（会议室开启"自动推送"时）。会议转写完成或失败时确定名单，之后扫码的人也会立即收到。
- **常驻名单**：会议室开启"自动推送"（默认开启）时，扫过码的人自动加入；管理后台可以按工号添加或移除，成员也可以在通知或扫码页里自己退出。公共会议室建议关闭自动推送。
- **参会人**：纪要生成后，扫过本场二维码的人会自动加到 Poco 听记的参会人中，之后扫码的人也会补上。只在常驻名单里、没有扫码的人不会加。每人只加一次，在听记里手动删除后不会重新加回。
- **工号**：以钉钉为准。优先取钉钉的工号字段；工号字段为空时，4–8 位数字的 userid 就是工号；都没有的人无法接收纪要。工号与 Poco 用户名通用。
- **推送**：转写完成后，先调 Poco 按工号授权，再发钉钉工作通知（「查看纪要」打开 Poco 纪要页）；失败时通知"纪要生成失败"，管理员重试成功后会再通知一次。

### 地址

| 路径 | 说明 |
|---|---|
| `/api/recordings/announce`、`/api/recordings`、`/api/heartbeat`、`/api/logs`、`/api/firmware/latest` | 设备接口 |
| `/firmware/rev<芯片版本>/<版本>.bin` | 固件下载（芯片版本为 1 或 3） |
| `/m/<code>` | 会议扫码页（设备二维码地址），需要钉钉登录 |
| `/rooms/<code>/unsubscribe` | 退出会议室常驻名单 |
| `/auth/dingtalk/callback` | 钉钉登录回调 |
| `/admin/` | 管理后台 |
| `/media/<token>` | 有时效的音频、日志下载链接 |

## 部署

1. 准备 Poco：
   - 新建一个**普通用户**账号（例如"会议录音机"），开启听记功能，生成一个 **global** 权限的 API Key。
   - Poco 需要支持"按工号追加听记授权"接口（`POST /api/v1/ai-notes/{note_id}/share-grants`）和"扫码添加参会人"接口（`POST /api/v1/ai-notes/{note_id}/scanned-participants`）。升级时先更新 Poco，再更新本服务，否则这期间的参会人会添加失败且不再重试。
   - 在 Poco 后台把听记时长上限调到最长会议时长以上，并按会议室数量调大转写并发。
2. 准备钉钉企业内部应用：
   - 拿到 AppKey、AppSecret、CorpId 和 AgentId；
   - 在应用的登录配置中添加回调地址 `<PUBLIC_BASE_URL>/auth/dingtalk/callback`；
   - 开通通讯录成员信息读权限和工作通知权限。
3. 服务器上只需要 `docker-compose.yml` 和 `.env` 两个文件。复制配置并填写，`IMAGE_TAG` 填要部署的版本号：

   ```bash
   cp .env.example .env
   ```

4. 启动：

   ```bash
   docker compose up -d
   ```

   每次启动会自动迁移数据库，首次启动还会创建存储桶和初始管理员账号。
5. 打开 `http://<服务器>:<HTTP_PORT>/admin/` 登录管理后台；设备上的"上传服务器"填写这台服务器的地址和 `HTTP_PORT`。

升级：把 `.env` 中的 `IMAGE_TAG` 改成新版本号，再执行 `docker compose pull && docker compose up -d`。

`PUBLIC_BASE_URL` 是二维码里的地址，手机必须能访问；如果对外使用 HTTPS 域名，在前面再加一层 HTTPS 反向代理转发到 `HTTP_PORT` 即可。

## 本地开发

```bash
# 后端（需要本机安装 ffmpeg）
cd server
cp ../.env.example .env   # 再补充 DATABASE_URL 和 S3_ENDPOINT（compose 部署时由 docker-compose.yml 注入）
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8100 --reload   # 接口和后台任务一起运行；.env 设 TASK_PULL_ENABLED=false 可不处理会议（也就不需要 ffmpeg）

# 前端（开发端口是唯一入口，和生产的 HTTP_PORT 一样：除管理后台页面外的请求都代理到 localhost:8100；设备和 PUBLIC_BASE_URL 都填这个端口）
cd web
pnpm install
pnpm dev
```

修改数据模型后生成迁移：`uv run alembic revision --autogenerate -m "说明"`。

## 发布版本

推送 `v` 开头的标签，GitHub Actions 会构建 `recorder-server`、`recorder-web` 两个镜像推送到 ghcr，并自动创建 Release：

```bash
git tag v1.0.0
git push origin v1.0.0
```

## 容量说明

- 心跳每台设备每分钟一次，每次只更新一行设备状态，不保存历史。
- 每个 `api` 进程同时最多接收 `MAX_CONCURRENT_UPLOADS` 个录音上传，超出的直接返回 503（在读取请求体之前），设备显示上传失败，由用户在会议历史中重新上传。
- 同时转码的会议数 = `API_WORKERS` × `TRANSCODE_CONCURRENCY`（多实例时再乘实例数）。
- 转写速度取决于 Poco 的转写并发，会议多时在 Poco 侧扩容。
- 原始录音（Ogg Opus，约 15 MB/小时）保留 `WAV_RETENTION_DAYS` 天后删除，mp3 长期保留（约 29 MB/小时）。

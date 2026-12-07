# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目简介

会议录音机后台：ESP32-P4 录音机上传会议录音 → 后台转码并提交 Poco 听记生成纪要 → 参会人扫设备上的会议二维码、钉钉登录后登记为接收人 → 纪要生成后按工号在 Poco 授权并推送钉钉工作通知。设备接口契约以固件仓库的 `docs/upload-api.md` 为准。

- `server/`：FastAPI + SQLAlchemy 2（async，asyncpg）+ Alembic + PostgreSQL + S3（minio 客户端，部署用 RustFS），Python 3.12，uv 管理依赖。
- `web/`：管理后台，基于 pure-admin-thin（Vue 3 + TypeScript + Element Plus + Tailwind + Pinia），pnpm 管理依赖。

## 常用命令

```bash
# 后端（在 server/ 下，读取 server/.env；本地转码需要 ffmpeg）
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8100 --reload
uv run alembic revision --autogenerate -m "说明"   # 修改 models.py 后生成迁移

# 前端（在 web/ 下）
pnpm install
pnpm dev          # 开发服务器，端口取 VITE_PORT
pnpm typecheck
pnpm lint         # eslint + prettier + stylelint（都带 --fix）
pnpm build        # 产物 base 为 /admin/
```

项目目前没有自动化测试，后端也没有配置 lint。

发布：推送 `v*` 标签，GitHub Actions 分别以 `server/`、`web/` 为构建上下文打出 `recorder-server`、`recorder-web` 两个镜像推到 ghcr。

## 端口与入口（容易搞混）

对外始终只有**一个端口**，钉钉扫码页、管理后台、硬件设备都用它，`PUBLIC_BASE_URL` 也填这个地址：

- 生产：`web` 容器里的 nginx（`web/nginx.conf`）监听 `HTTP_PORT`，`/admin/` 返回前端静态页面，其余请求全部转发到 `api`；`/api/recordings` 关闭请求缓冲，让后端能在读取请求体之前返回 503。
- 本地开发：vite 开发服务器就是这个唯一入口，`web/vite.config.ts` 用一条正则把 `/admin/api`、`/api`、`/firmware`、`/media`、`/m`、`/rooms`、`/auth` 代理到后端 `localhost:8100`。新增后端顶层路径时要同时改 vite 代理（nginx 默认全部转发，不用改）。
- 个人的本地端口写在 `web/.env.development.local`（已被 `*.local` 忽略），不要改共用的 `web/.env.development`。

## 后端架构

- `app/main.py`：lifespan 中创建存储桶、写入初始管理员；`TASK_PULL_ENABLED=true` 时在**同一进程**里启动后台任务。后台任务异常退出时进程会给自己发 SIGTERM，由 uvicorn 或容器负责重启。`UploadLimitMiddleware` 按进程限制同时上传的录音数量。
- 路由（`app/api/`）：`device.py` 设备接口和固件下载；`room.py` 扫码页 `/m/<code>`（Jinja 模板 `app/templates/`）、退出常驻名单和钉钉登录回调；`media.py` 有时效的音频、日志下载链接；`admin.py` 管理后台接口，统一以 `/admin/api` 开头，JWT 鉴权（`security.require_admin`）。
- `app/worker.py`：多个并发循环，`process_loop`（数量为 `TRANSCODE_CONCURRENCY`）→ `poll_loop` → `notify_loop` → `cleanup_loop`。会议状态流转：`announced → uploaded → processing → queued → transcribing → summarizing → completed/failed`。失败按 2、4、8、16 分钟退避重试，共 5 次。
- **多实例并发安全**：`api` 不保存本地状态，可以多进程、多机部署。所有领取任务的查询都用 `with_for_update(skip_locked=True)`，处理中的会议用 `locked_until` 作为租约。新增后台任务时要沿用这个模式。数据库迁移在 `alembic/env.py` 里用 PostgreSQL advisory lock 串行执行，容器启动时自动迁移（`server/start.sh`）。
- 转写服务抽象在 `app/transcriber/base.py`，目前实现是 `poco.py`。所有听记都属于 Poco 上一个专用账号，再按工号授权给接收人；更换转写服务只需新增一个实现。
- 工号以钉钉为准（`dingtalk.employee_number`）：优先取工号字段，为空时 4–8 位数字的 userid 就是工号；工号与 Poco 用户名通用。
- 固件按 ESP32-P4 芯片主版本（`chip_rev`，1 或 3）分开管理，两种芯片的固件互不通用：上传时从固件镜像头的 `min_chip_rev_full` 自动识别芯片版本，版本号在同一芯片内比较；设备检查更新时带 `chip_rev` 参数，不带时按 3 处理。
- 固件检查更新接口返回的下载地址取自 `request.base_url`（设备当前访问的地址），不是 `PUBLIC_BASE_URL`。代理时必须保留 Host 头：nginx 已设置 `proxy_set_header Host $http_host`，vite 代理必须用对象写法 `{ target }`（字符串简写会默认开启 `changeOrigin`，把 Host 改成 localhost:8100）。

## 前端

- 业务接口和类型集中在 `web/src/api/recorder.ts`，页面在 `web/src/views/`（devices、rooms、meetings、firmware、logs），路由在 `web/src/router/modules/recorder.ts`。
- 生产环境 `VITE_PUBLIC_PATH=/admin/`，路由使用 hash 模式。

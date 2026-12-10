# CharmastBatteryTrackingSystem

面向多品牌电池产品的资料管理与消费者扫码系统。员工在后台建档、生成二维码、编辑扫码页并提交发布。消费者扫描产品二维码，通过对应品牌域名查看已发布的产品资料和附件。

## 功能

- 按品牌管理产品型号、颜色、批次和资料模板，支持 Excel 导入与快速建档。
- 在同一型号下生成多个二维码。每个码绑定固定访问地址，独立维护和预览扫码页。支持下载 PNG、SVG 和批量导出，ZIP 内附 CSV、XLSX 清单。
- 管理产品图片、报告、证书和说明书。文件库支持上传校验、SHA-256 内容复用、版本管理和跨品牌授权，可配置腾讯云私有对象存储（COS）。
- 管理扫码页草稿、审核和发布。后台任务生成静态页面与附件快照，Nginx 提供消费者访问。
- 管理员工账号、角色和操作权限，在业务审计中查询关键操作记录。

## 技术栈与目录

| 目录 | 职责 |
| --- | --- |
| [`frontend/`](./frontend/) | 基于 Vue、Vue Vben Admin、Ant Design Vue 和 Vite 的员工后台。 |
| [`backend/`](./backend/) | Python 3.13、FastAPI、PostgreSQL 17、数据库迁移和持久化任务 worker。 |
| [`docker/`](./docker/) | Docker Compose 配置、PostgreSQL 与消费者扫码页的 Nginx 配置。 |

## 本机启动

以下命令使用 Windows PowerShell。准备 Docker Desktop（Linux 容器）、Python 3.13、Node.js 22.18+（22.x）或 24.12+（24.x），以及 npm 11 或更新版本。

### 1. 配置并启动数据库

首次启动时，在仓库根目录复制两份环境模板。

```powershell
Copy-Item docker/.env.example docker/.env
Copy-Item backend/.env.example backend/.env
```

在 `docker/.env` 设置 `POSTGRES_PASSWORD`。在 `backend/.env` 的 `DATABASE_URL` 中，将 `REPLACE_WITH_ENCODED_PASSWORD` 替换为同一密码的 URL 编码值。默认数据库地址是 `127.0.0.1:5432`。若调整 `POSTGRES_PORT`，同步更新 `DATABASE_URL` 中的端口。[Docker 环境模板](./docker/.env.example) · [后端环境模板](./backend/.env.example)

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml up -d --wait db
```

### 2. 启动 API

从仓库根目录进入 `backend/`，创建虚拟环境、安装依赖并应用迁移。首次初始化时运行管理员开户命令，按终端提示输入两次密码。已有管理员时跳过 `app.modules.auth.bootstrap` 这一步。

```powershell
Set-Location backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m app.migrate
.\.venv\Scripts\python.exe -m app.modules.auth.bootstrap --username administrator --display-name '本机管理员'
$env:PBDMPS_ALLOW_INSECURE_LOCAL_AUTH = '1'
.\.venv\Scripts\python.exe -m app.main
```

`PBDMPS_ALLOW_INSECURE_LOCAL_AUTH` 仅用于本机回环 HTTP 登录。[API 就绪检查](http://127.0.0.1:3000/health/ready)

### 3. 启动员工后台

另开一个 PowerShell 窗口，从仓库根目录进入 `frontend/`。

```powershell
Set-Location frontend
npm ci
npm run dev
```

打开员工后台，输入刚建立的管理员账号和密码，完成滑块验证并登录，然后选择品牌。Vite 将 `/api/v1` 请求代理到本机 `3000` 端口。[打开员工后台](http://127.0.0.1:5666)

### 4. 联调文件校验与发布

文件校验、批量导出和静态快照构建由 worker 执行。保留上面启动的本机 API，在仓库根目录启动 worker 和公开 Nginx。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app up -d --build db migrate worker public
```

联调扫码发布还需在测试环境配置对应的品牌主机名和 HTTPS。文件库可使用默认的本地存储运行。[Compose 配置](./docker/docker-compose.yaml) · [后端开发说明](./backend/README.md) · [前端开发说明](./frontend/README.md)

## 分支与检查

日常开发在 `dev`。验证通过后提交到 `dev`，版本固化时再合并到 `main`。

在 `backend/` 运行 `.\.venv\Scripts\python.exe -m pytest -q`。数据库集成测试需要将 `TEST_DATABASE_URL` 指向独立测试实例。在 `frontend/` 运行 `npm run check:type` 检查类型，运行 `npm run build` 构建员工后台。

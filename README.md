# CharmastBatteryTrackingSystem

多品牌电池产品资料管理与追溯系统。员工在后台维护品牌、型号和生产批次，并为消费者扫码页准备产品资料。

## 分支状态

`main` 保留初始开发基线，包含员工登录、品牌工作区、型号与颜色管理、批次建档，以及型号默认资料与批次草稿的复用。

当前开发版的型号二维码、文件库和扫码页审核发布流程在 `dev`。 [开发版 README](https://github.com/YKkksss/CharmastBatteryTrackingSystem/blob/dev/README.md)

## 技术栈与目录

| 目录 | 内容 |
| --- | --- |
| [frontend/](./frontend/) | 员工后台，使用 Vue Vben Admin、Ant Design Vue、Vite 和 pnpm。 |
| [backend/](./backend/) | Python 3.13、FastAPI、数据库迁移与后台任务。 |
| [docker/](./docker/) | PostgreSQL 17、Nginx 和 Docker Compose 配置。 |
| [docs/](./docs/) | 系统设计、数据结构、接口与界面文档。 |

## 本机启动

以下命令用于新的 Windows 开发环境。准备 Docker Desktop（Linux 容器）、Python 3.13、Node.js 22.18 及以上的 22.x 或 24.12 及以上的 24.x，以及 `pnpm@11.16.0`。

### 1. 配置数据库

在仓库根目录复制两份环境模板。

```powershell
Copy-Item docker/.env.example docker/.env
Copy-Item backend/.env.example backend/.env
```

在 `docker/.env` 中设置 `POSTGRES_PASSWORD`，然后用同一密码的 URL 编码值替换 `backend/.env` 中 `DATABASE_URL` 的 `REPLACE_WITH_ENCODED_PASSWORD`。数据库默认使用本机 `5432` 端口。若修改 `POSTGRES_PORT`，同步修改 `DATABASE_URL` 中的端口。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml up -d --wait db
```

### 2. 启动后端

从仓库根目录进入 `backend/`，创建虚拟环境、安装依赖并应用迁移。首次运行时执行开户命令，按提示设置管理员密码。

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m app.migrate
.\.venv\Scripts\python.exe -m app.modules.auth.bootstrap --username administrator --display-name '本机管理员'
$env:PBDMPS_ALLOW_INSECURE_LOCAL_AUTH = '1'
.\.venv\Scripts\python.exe -m app.main
```

开发 API 默认监听 `127.0.0.1:3000`。 [后端说明](./backend/README.md) · [API 就绪检查](http://127.0.0.1:3000/health/ready)

### 3. 启动员工后台

另开一个 PowerShell 窗口，从仓库根目录进入 `frontend/`。

```powershell
Set-Location frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开员工后台，用刚创建的管理员账号登录并选择品牌。 [本机员工后台](http://127.0.0.1:5666/) · [前端说明](./frontend/README.md)

## 第三方许可

项目保留第三方组件各自的许可证和版权声明。 [第三方开源许可清单](./docs/第三方开源许可清单.md)

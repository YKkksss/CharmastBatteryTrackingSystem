# 运行日志归档

生产 `pbdmps` 和本机 `pbdmps`、`pbdmps-dev` 的 Compose 容器共用一个 10 GB 运行日志预算。采集器按 Compose 项目标记发现服务，覆盖运行中和仍保留的已退出容器。FastAPI、Vite 等宿主机开发进程通过 `collect.py run` 采集。记录保留环境、服务、容器和源时间。

归档写入 `/var/lib/pbdmpslogs/archive`。每段最多 16 MiB，追加前按归档顺序删除最早的整段。归档数据上限为 9,000,000,000 字节，挂载文件最大 9,200,000,000 字节，剩余 800 MB 作为所有机器的 Docker 日志缓冲、采集状态和控制文件预留。每个 Compose 容器维持 `local` 驱动的 `10m × 3`。新增环境或增减容器后，按所有仍留存的容器核对缓冲总量。数据库 `audit_events` 作为业务审计数据独立归档。

Docker 日志在归档确认后才记录采集游标。归档服务暂时不可用时可以补传 Docker 仍保留的日志。持续断线且源端缓冲已经轮转时，已覆盖的日志会丢失。宿主机进程的缓冲保存在有限内存中，同样优先保留最新输出。

## 生产安装

将 `archive.py`、`collect.py` 和 `receive.py` 安装到 `/opt/pbdmps-log-tools`，属主为 `root`，脚本权限为 `0644`。创建系统用户 `pbdmps-logs`，将 `*.service` 和 `*.mount` 安装到 `/etc/systemd/system`。将两枚独立的随机令牌放在 `/etc/pbdmps-logging/production.token` 和 `/etc/pbdmps-logging/development.token`，令牌文件权限为 `0600`。

首次安装时，为日志创建独立文件系统。以下命令适用于尚无日志镜像的新环境。

```sh
sudo install -d -m 0755 /var/lib/pbdmpslogs
test ! -e /var/lib/pbdmps-runtime-logs.img
sudo install -m 0600 /dev/null /var/lib/pbdmps-runtime-logs.img
sudo truncate -s 9200000000 /var/lib/pbdmps-runtime-logs.img
sudo mkfs.ext4 -F -m 0 -i 262144 -J size=32 /var/lib/pbdmps-runtime-logs.img
sudo systemctl daemon-reload
sudo systemctl enable --now var-lib-pbdmpslogs.mount
sudo install -d -o pbdmps-logs -g pbdmps-logs -m 0700 /var/lib/pbdmpslogs/archive
sudo systemctl enable --now pbdmps-log-archive.service pbdmps-log-collector.service
curl -fsS http://127.0.0.1:17163/health/ready
```

把 `caddy-ingest.caddyfile` 合入员工 HTTPS 站点，保留员工站点现有的默认转发。验证 Caddy 配置后重载。归档进程仅监听回环地址，Caddy 只转发指定路径的 POST。开发机用 HTTPS 和开发令牌写入。

## Windows 开发

把开发令牌存入仅本人和系统可读取的目录，再启用项目容器采集。

```powershell
$archiveUrl = 'https://实际员工入口/__pbdmps_logs_ingest'
$logToken = Join-Path $env:LOCALAPPDATA 'PBDMPS/runtime-logging/development.token'
& .\docker\logging\start-windows-collector.ps1 -ArchiveUrl $archiveUrl -TokenFile $logToken
```

宿主机服务使用同一采集器启动。FastAPI 的环境变量仍按本机配置准备。

```powershell
$collector = (Resolve-Path -LiteralPath './docker/logging/collect.py').Path
Push-Location backend
python -B $collector run --environment development --service api --url $archiveUrl --token-file $logToken --echo -- ./.venv/Scripts/python.exe -u -m app.main
Pop-Location
python -B $collector run --environment development --service vite --url $archiveUrl --token-file $logToken --echo -- npm.cmd --prefix frontend run dev
```

`--echo` 同时显示到开发终端。后台运行时省略该选项。故障时可查看 `sudo journalctl -u pbdmps-log-archive.service -u pbdmps-log-collector.service`。容器最近输出仍可以用 `docker compose logs` 查阅。

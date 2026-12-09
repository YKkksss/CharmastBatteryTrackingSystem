from argparse import ArgumentParser, REMAINDER
from base64 import b64encode
from collections import deque
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from subprocess import DEVNULL, PIPE, STDOUT, Popen, run
import sys
from threading import Condition, Thread, Timer
from time import monotonic, sleep
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


MAX_PAYLOAD_BYTES = 256 * 1024
MAX_LINE_BYTES = 16 * 1024
COMMAND_QUEUE_LENGTH = 256
CONTAINER_BATCH_LIMIT = 8
BACKGROUND_CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LABEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
ENVIRONMENT_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,31}")
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,256}")
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
DOCKER_LINE = re.compile(rb"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z (.*)", re.DOTALL)
WINDOWS_POST = """
$ErrorActionPreference = 'Stop'
$token = [IO.File]::ReadAllText($env:PBDMPS_LOG_TOKEN_FILE).Trim()
if ($token -cnotmatch '^[A-Za-z0-9_-]{32,256}$') { exit 2 }
$buffer = [IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($buffer)
$result = Invoke-WebRequest -Uri $env:PBDMPS_LOG_DESTINATION -Method Post `
    -ContentType 'application/json' -Body $buffer.ToArray() `
    -Headers @{Authorization = 'Bearer ' + $token} -TimeoutSec 15 `
    -SkipHttpErrorCheck -MaximumRedirection 0
[Console]::WriteLine([int]$result.StatusCode)
"""


class DeliveryError(Exception):
    pass


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def log_failure(message):
    print(message, file=sys.stderr, flush=True)


class Sender:
    def __init__(self, url, token_file, windows_powershell="pwsh"):
        target = urlsplit(url)
        localhost = target.hostname in {"127.0.0.1", "::1", "localhost"}
        if (target.scheme != "https" and not (target.scheme == "http" and localhost)
                or not target.hostname or target.username or target.password or target.fragment):
            raise ValueError("归档入口须使用 HTTPS，本机回环入口可使用 HTTP")
        self.url = url
        self.token_file = Path(token_file)
        self.use_windows_https = sys.platform == "win32" and target.scheme == "https"
        self.windows_powershell = windows_powershell
        proxy = ProxyHandler({}) if localhost else ProxyHandler()
        self.opener = build_opener(proxy, RejectRedirects())

    def __call__(self, payload):
        if self.use_windows_https:
            self.post_windows(payload)
            return
        try:
            token = self.token_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError) as error:
            raise DeliveryError("无法读取归档令牌") from error
        if not TOKEN_PATTERN.fullmatch(token):
            raise DeliveryError("归档令牌格式不正确")
        request = Request(self.url, data=payload, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        }, method="POST")
        try:
            with self.opener.open(request, timeout=5) as response:
                if not 200 <= response.status < 300:
                    raise DeliveryError(f"归档入口返回 HTTP {response.status}")
        except URLError as error:
            status = getattr(error, "code", None)
            if status is not None:
                raise DeliveryError(f"归档入口返回 HTTP {status}") from error
            raise DeliveryError("归档入口暂时无法连接") from error

    def post_windows(self, payload):
        command = b64encode(WINDOWS_POST.encode("utf-16le")).decode("ascii")
        client_environment = {
            **os.environ,
            "PBDMPS_LOG_DESTINATION": self.url,
            "PBDMPS_LOG_TOKEN_FILE": str(self.token_file.resolve()),
        }
        try:
            result = run(
                [self.windows_powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                input=payload, stdout=PIPE, stderr=DEVNULL, env=client_environment,
                creationflags=BACKGROUND_CREATION_FLAGS, timeout=20, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DeliveryError("归档入口暂时无法连接") from error
        if result.returncode == 2:
            raise DeliveryError("归档令牌格式不正确")
        status = result.stdout.strip()
        if result.returncode != 0 or not re.fullmatch(rb"[1-5][0-9]{2}", status):
            raise DeliveryError("归档入口暂时无法连接")
        if not 200 <= int(status) < 300:
            raise DeliveryError(f"归档入口返回 HTTP {int(status)}")


def bounded_lines(stream):
    while line := stream.readline(MAX_LINE_BYTES + 1):
        if len(line) > MAX_LINE_BYTES:
            tail = line
            while tail and not tail.endswith(b"\n"):
                tail = stream.readline(MAX_LINE_BYTES + 1)
            yield line[:MAX_LINE_BYTES] + b" [truncated]"
        else:
            yield line.rstrip(b"\r\n")


def encode_record(record):
    return json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def build_payload(records):
    size = 2
    batch = []
    for payload in records:
        extra = len(payload) + bool(batch)
        if size + extra > MAX_PAYLOAD_BYTES:
            break
        batch.append(payload)
        size += extra
    return b"[" + b",".join(batch) + b"]", len(batch)


def discover_containers(executable, projects):
    containers = {}
    for project in projects:
        result = run([
            executable, "container", "ls", "--all", "--no-trunc",
            "--filter", f"label=com.docker.compose.project={project}",
            "--format", '{{.ID}} {{.Label "com.docker.compose.service"}}',
        ], capture_output=True, timeout=10, check=True, text=True, encoding="utf-8",
            creationflags=BACKGROUND_CREATION_FLAGS)
        for line in result.stdout.splitlines():
            container, _, service = line.partition(" ")
            if CONTAINER_ID.fullmatch(container) and LABEL_PATTERN.fullmatch(service):
                containers[container] = service
    return containers


def normalize_docker_line(line):
    matched = DOCKER_LINE.fullmatch(line)
    if matched is None:
        return None
    second, fraction, message = matched.groups()
    stamp = (second + b"." + (fraction or b"").ljust(9, b"0") + b"Z").decode("ascii")
    return stamp, message.decode("utf-8", errors="replace")


def load_cursors(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(saved, dict):
        raise ValueError("容器采集进度格式不正确")
    return {
        container: (cursor[0], cursor[1])
        for container, cursor in saved.items()
        if CONTAINER_ID.fullmatch(container) and isinstance(cursor, list) and len(cursor) == 2
        and isinstance(cursor[0], str) and isinstance(cursor[1], int) and cursor[1] > 0
    }


def save_cursors(path, cursors):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(cursors, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def capture_container(args, sender, container, service, cursors, state_file):
    starting_stamp, starting_count = cursors.get(container, ("", 0))
    command = [args.docker_command, "logs", "--timestamps"]
    if starting_stamp:
        command.extend(["--since", starting_stamp])
    command.append(container)
    with Popen(command, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT,
               creationflags=BACKGROUND_CREATION_FLAGS) as process:
        timeout = Timer(30, process.kill)
        timeout.start()
        try:
            batch = []
            size = 2
            previous_stamp = ""
            same_stamp = 0
            checkpoint = None
            sent = 0
            for raw in bounded_lines(process.stdout):
                entry = normalize_docker_line(raw)
                if entry is None:
                    continue
                stamp, message = entry
                same_stamp = same_stamp + 1 if stamp == previous_stamp else 1
                previous_stamp = stamp
                if stamp < starting_stamp or (stamp == starting_stamp and same_stamp <= starting_count):
                    continue
                encoded = encode_record({
                    "environment": args.environment,
                    "service": service,
                    "timestamp": stamp,
                    "message": message,
                    "container": container[:12],
                    "stream": "combined",
                })
                if size + len(encoded) + bool(batch) > MAX_PAYLOAD_BYTES:
                    sender(b"[" + b",".join(batch) + b"]")
                    cursors[container] = checkpoint
                    save_cursors(state_file, cursors)
                    sent += 1
                    if sent >= CONTAINER_BATCH_LIMIT:
                        return True
                    batch = []
                    size = 2
                size += len(encoded) + bool(batch)
                batch.append(encoded)
                checkpoint = (stamp, same_stamp)
            if process.wait() != 0:
                raise DeliveryError(f"读取容器 {service} 日志失败")
            if batch:
                sender(b"[" + b",".join(batch) + b"]")
                cursors[container] = checkpoint
                save_cursors(state_file, cursors)
        finally:
            timeout.cancel()
            if process.poll() is None:
                process.kill()
    return False


def collect_docker(args, sender):
    state_file = Path(args.state_file) if args.state_file else (
        Path(args.token_file).with_name(f"docker-{args.environment}-cursors.json")
    )
    cursors = load_cursors(state_file)
    previous_error = None
    while True:
        backlog = False
        try:
            containers = discover_containers(args.docker_command, args.project)
            known = {container: cursor for container, cursor in cursors.items() if container in containers}
            if known != cursors:
                cursors = known
                save_cursors(state_file, cursors)
            for container, service in containers.items():
                if capture_container(args, sender, container, service, cursors, state_file):
                    backlog = True
            previous_error = None
        except (DeliveryError, OSError, TimeoutError) as error:
            summary = str(error)
            if previous_error != summary:
                log_failure(summary)
                previous_error = summary
        except Exception as error:
            if previous_error != type(error):
                log_failure(f"容器日志采集暂时失败（{type(error).__name__}）")
                previous_error = type(error)
        if args.once:
            return 1 if previous_error else 0
        sleep(0.1 if backlog and previous_error is None else args.interval)


def capture_command(args, sender):
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise ValueError("请提供需采集的启动命令")
    ready = Condition()
    records = deque(maxlen=COMMAND_QUEUE_LENGTH)
    finished_at = None
    errors = False

    def read_output(stream):
        nonlocal finished_at
        try:
            for line in bounded_lines(stream):
                message = line.decode("utf-8", errors="replace")
                if args.echo:
                    print(message, flush=True)
                stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
                encoded = encode_record({
                    "environment": args.environment,
                    "service": args.service,
                    "timestamp": stamp,
                    "message": message,
                    "stream": "combined",
                })
                with ready:
                    records.append(encoded)
                    ready.notify()
        finally:
            with ready:
                finished_at = monotonic()
                ready.notify()

    with Popen(command, stdout=PIPE, stderr=STDOUT) as process:
        Thread(target=read_output, args=(process.stdout,), daemon=True).start()
        try:
            while True:
                with ready:
                    ready.wait_for(lambda: records or finished_at is not None)
                    if not records or (finished_at is not None and monotonic() - finished_at >= 6):
                        break
                    snapshot = list(records)
                body, length = build_payload(snapshot)
                try:
                    sender(body)
                    errors = False
                except (DeliveryError, OSError) as error:
                    if not errors:
                        log_failure(f"宿主机日志暂存于内存（{error}）")
                        errors = True
                    sleep(1)
                    continue
                acknowledged = {id(record) for record in snapshot[:length]}
                with ready:
                    while records and id(records[0]) in acknowledged:
                        records.popleft()
        finally:
            if process.poll() is None and finished_at is None:
                process.terminate()
        return process.wait()


def label(value):
    if not LABEL_PATTERN.fullmatch(value):
        raise ValueError("项目、环境和服务名称须由字母、数字、句点、横线或下划线组成")
    return value


def environment(value):
    if not ENVIRONMENT_PATTERN.fullmatch(value):
        raise ValueError("环境名称须以小写字母开头，且只含小写字母、数字或横线")
    return value


def main():
    shared = ArgumentParser(add_help=False)
    shared.add_argument("--environment", required=True, type=environment)
    shared.add_argument("--url", required=True)
    shared.add_argument("--token-file", required=True)
    shared.add_argument("--windows-powershell", default="pwsh")
    parser = ArgumentParser()
    modes = parser.add_subparsers(dest="mode", required=True)
    docker = modes.add_parser("docker", parents=[shared])
    docker.add_argument("--project", required=True, action="append", type=label)
    docker.add_argument("--state-file")
    docker.add_argument("--docker-command", default="docker")
    docker.add_argument("--interval", type=float, default=2)
    docker.add_argument("--once", action="store_true")
    host = modes.add_parser("run", parents=[shared])
    host.add_argument("--service", required=True, type=label)
    host.add_argument("--echo", action="store_true")
    host.add_argument("command", nargs=REMAINDER)
    args = parser.parse_args()
    try:
        sender = Sender(args.url, args.token_file, args.windows_powershell)
        if args.mode == "run":
            return capture_command(args, sender)
        if args.interval < 0.1:
            parser.error("--interval 须不小于 0.1 秒")
        return collect_docker(args, sender)
    except (OSError, ValueError) as error:
        log_failure(str(error))
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

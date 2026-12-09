import argparse
import hmac
import ipaddress
import json
import re
import signal
import sys
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic

from archive import LogArchive


INGEST_PATH = "/__pbdmps_logs_ingest"
READY_PATH = "/health/ready"
MAX_REQUEST_BYTES = 256 * 1024
MAX_BATCH_RECORDS = 2048
ENVIRONMENT_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
SOURCE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
TOKEN_VALUE = re.compile(r"[A-Za-z0-9_-]{32,256}")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})", re.ASCII)
REQUIRED_FIELDS = {"environment", "service", "timestamp", "message"}
OPTIONAL_FIELDS = {"stream", "container"}


def valid_record(record: object) -> bool:
    if not isinstance(record, dict) or not REQUIRED_FIELDS <= record.keys() <= REQUIRED_FIELDS | OPTIONAL_FIELDS:
        return False
    if not all(isinstance(value, str) for value in record.values()):
        return False
    if not ENVIRONMENT_NAME.fullmatch(record["environment"]) or not SOURCE_NAME.fullmatch(record["service"]):
        return False
    if "stream" in record and record["stream"] not in {"stdout", "stderr", "combined"}:
        return False
    if "container" in record and not SOURCE_NAME.fullmatch(record["container"]):
        return False
    if not TIMESTAMP.fullmatch(record["timestamp"]):
        return False
    try:
        datetime.fromisoformat(record["timestamp"])
        record["message"].encode("utf-8")
    except ValueError:
        return False
    return True


class LogReceiver(HTTPServer):
    request_queue_size = 32
    timeout = 0.5

    def __init__(self, address, archive, source_tokens):
        super().__init__(address, IngestHandler)
        self.archive = archive
        self.source_tokens = source_tokens
        self.archive_ready = True
        self.requires_restart = False
        self.next_error_report = 0.0

    def source_environment(self, authorization):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not TOKEN_VALUE.fullmatch(token):
            return None
        environment = None
        for source, expected in self.source_tokens.items():
            if hmac.compare_digest(token, expected):
                environment = source
        return environment

    def report_error(self, error):
        now = monotonic()
        if now >= self.next_error_report:
            print(f"运行日志接收异常（{type(error).__name__}）", file=sys.stderr, flush=True)
            self.next_error_report = now + 60

    def handle_error(self, request, client_address):
        error = sys.exception()
        if error is not None and not isinstance(error, (ConnectionError, TimeoutError)):
            self.report_error(error)


class IngestHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, format, *args):
        pass

    def reply(self, status, body=b""):
        self.send_response_only(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        if status != HTTPStatus.NO_CONTENT:
            self.send_header("Content-Length", str(len(body)))
        if body:
            self.send_header("Content-Type", "application/json")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if self.path != READY_PATH:
            self.reply(HTTPStatus.NOT_FOUND)
        elif self.server.archive_ready:
            self.reply(HTTPStatus.OK, b'{"status":"ready"}')
        else:
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b'{"status":"unavailable"}')

    def do_POST(self):
        if self.path != INGEST_PATH:
            self.reply(HTTPStatus.NOT_FOUND)
            return
        authorizations = self.headers.get_all("Authorization", [])
        environment = self.server.source_environment(authorizations[0]) if len(authorizations) == 1 else None
        if environment is None:
            self.reply(HTTPStatus.UNAUTHORIZED)
            return
        if self.headers.get_content_type() != "application/json":
            self.reply(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or self.headers.get("Transfer-Encoding") or not re.fullmatch(r"[0-9]{1,9}", lengths[0]):
            self.reply(HTTPStatus.BAD_REQUEST)
            return
        length = int(lengths[0])
        if length > MAX_REQUEST_BYTES:
            self.reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        try:
            body = self.rfile.read(length)
            records = json.loads(body.decode("utf-8")) if len(body) == length else None
        except (ValueError, RecursionError):
            records = None
        except TimeoutError:
            self.reply(HTTPStatus.REQUEST_TIMEOUT)
            return
        if not isinstance(records, list) or not 1 <= len(records) <= MAX_BATCH_RECORDS or not all(map(valid_record, records)):
            self.reply(HTTPStatus.BAD_REQUEST)
            return
        if any(record["environment"] != environment for record in records):
            self.reply(HTTPStatus.FORBIDDEN)
            return
        try:
            for record in records:
                self.server.archive.append(record)
        except (OSError, RuntimeError, ValueError) as error:
            self.server.archive_ready = False
            self.server.requires_restart = isinstance(error, RuntimeError)
            self.server.report_error(error)
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE)
            return
        self.server.archive_ready = True
        self.reply(HTTPStatus.NO_CONTENT)


def read_source_tokens(specifications):
    tokens = {}
    if not specifications:
        raise ValueError("请配置日志来源令牌")
    for specification in specifications:
        environment, _, filename = specification.partition("=")
        path = Path(filename)
        if not ENVIRONMENT_NAME.fullmatch(environment) or environment in tokens or not path.is_absolute():
            raise ValueError("日志来源必须是唯一环境名及绝对令牌路径")
        with path.open(encoding="ascii") as source:
            token = source.read(258).strip()
            if source.read(1) or not TOKEN_VALUE.fullmatch(token) or token in tokens.values():
                raise ValueError("每个日志来源需要独立令牌")
        tokens[environment] = token
    return tokens


def loopback_host(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("监听地址必须是 IPv4 回环地址") from error
    if not address.is_loopback:
        raise argparse.ArgumentTypeError("监听地址必须是 IPv4 回环地址")
    return value


def main():
    parser = argparse.ArgumentParser(description="接收项目运行日志并写入共用归档")
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--max-bytes", required=True, type=int)
    parser.add_argument("--segment-bytes", default=1024 * 1024, type=int)
    parser.add_argument("--source-token", action="append", default=[], metavar="ENV=/TOKENFILE")
    parser.add_argument("--token-file", type=Path)
    parser.add_argument("--host", default="127.0.0.1", type=loopback_host)
    parser.add_argument("--port", default=17095, type=int)
    args = parser.parse_args()
    if args.token_file:
        args.source_token.append(f"production={args.token_file}")
    try:
        tokens = read_source_tokens(args.source_token)
    except (OSError, ValueError) as error:
        parser.error(f"日志来源令牌配置无效（{type(error).__name__}）")

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    with LogArchive(args.directory, args.max_bytes, args.segment_bytes) as archive:
        with LogReceiver((args.host, args.port), archive, tokens) as server:
            while running and not server.requires_restart:
                server.handle_request()
            if server.requires_restart:
                raise SystemExit(1)


if __name__ == "__main__":
    main()

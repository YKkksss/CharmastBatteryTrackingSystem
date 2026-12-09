import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from archive import LogArchive
from receive import INGEST_PATH, MAX_REQUEST_BYTES, READY_PATH, LogReceiver, read_source_tokens


TOKENS = {"production": "p" * 42, "development": "d" * 42}


def record(environment, message):
    return {
        "environment": environment,
        "service": "worker",
        "timestamp": "2026-12-09T13:00:00.123456789Z",
        "message": message,
        "stream": "combined",
    }


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.archive = self.enterContext(LogArchive(self.directory, max_bytes=640, segment_bytes=256))
        self.server = self.enterContext(LogReceiver(("127.0.0.1", 0), self.archive, TOKENS))
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, token=None, content_type="application/json", content_length=None):
        headers = {"Content-Type": content_type}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if content_length is not None:
            headers["Content-Length"] = str(content_length)
        client = http.client.HTTPConnection(*self.server.server_address, timeout=2)
        try:
            client.request(method, path, body=body, headers=headers)
            with client.getresponse() as response:
                return response.status, response.read()
        finally:
            client.close()

    def post(self, records, environment):
        return self.request("POST", INGEST_PATH, json.dumps(records).encode(), TOKENS[environment])[0]

    def archived_records(self):
        files = sorted(self.directory.glob("*.ndjson"))
        return [json.loads(line) for path in files for line in path.read_text(encoding="utf-8").splitlines()]

    def test_sources_share_one_limit_and_oldest_records_expire(self):
        self.assertEqual(self.post([record("production", "启动")], "production"), 204)
        self.assertEqual(self.post([record("development", "联调")], "development"), 204)
        self.assertEqual([item["message"] for item in self.archived_records()], ["启动", "联调"])

        for index in range(12):
            environment = "production" if index % 2 == 0 else "development"
            self.assertEqual(self.post([record(environment, str(index))], environment), 204)
            self.assertLessEqual(sum(path.stat().st_size for path in self.directory.glob("*.ndjson")), 640)

        retained = self.archived_records()
        self.assertEqual([item["message"] for item in retained[-2:]], ["10", "11"])
        self.assertEqual({item["environment"] for item in retained}, {"production", "development"})
        self.assertNotIn("启动", [item["message"] for item in retained])

    def test_requires_own_environment_token(self):
        self.assertEqual(self.request("POST", INGEST_PATH, b"[]", "x" * 42)[0], 401)
        self.assertEqual(self.post([record("production", "wrong identity")], "development"), 403)
        self.assertEqual(self.archived_records(), [])

    def test_validates_entire_batch_before_archiving(self):
        verified = record("production", "valid")
        malformed = {**verified, "timestamp": "2026-13-09T13:00:00Z"}
        unsafe_string = {**verified, "message": "\ud800"}
        self.assertEqual(self.post([verified, malformed], "production"), 400)
        self.assertEqual(self.post([verified, unsafe_string], "production"), 400)
        self.assertEqual(self.post([verified, {**verified, "extra": "unexpected"}], "production"), 400)
        self.assertEqual(self.archived_records(), [])

    def test_enforces_payload_limit_and_health_ready(self):
        self.assertEqual(self.request("GET", READY_PATH), (200, b'{"status":"ready"}'))
        self.assertEqual(self.request("POST", "/other", b"[]", TOKENS["production"])[0], 404)
        response = self.request("POST", INGEST_PATH, token=TOKENS["production"], content_length=MAX_REQUEST_BYTES + 1)
        self.assertEqual(response[0], 413)
        self.assertEqual(self.archived_records(), [])


class SourceTokenTest(unittest.TestCase):
    def test_token_files_require_unique_sources_and_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = {environment: Path(directory) / environment for environment in TOKENS}
            for environment, path in paths.items():
                path.write_text(TOKENS[environment] + "\n", encoding="ascii")
            specifications = [f"{environment}={path}" for environment, path in paths.items()]
            self.assertEqual(read_source_tokens(specifications), TOKENS)

            paths["development"].write_text(TOKENS["production"], encoding="ascii")
            with self.assertRaises(ValueError):
                read_source_tokens(specifications)


if __name__ == "__main__":
    unittest.main()

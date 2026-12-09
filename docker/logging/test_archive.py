import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from archive import LogArchive, SEGMENT_NAME, encode_record


def segments(directory: Path) -> list[Path]:
    return sorted(path for path in directory.iterdir() if SEGMENT_NAME.fullmatch(path.name))


def read_records(directory: Path) -> list[dict]:
    return [
        json.loads(line) for path in segments(directory)
        for line in path.read_text(encoding="utf-8").split("\n") if line
    ]


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)

    def physical_length(self) -> int:
        return sum(path.stat().st_size for path in segments(self.directory))

    def test_all_sources_share_one_budget_and_remove_oldest_segments(self):
        log = [{"source": source, "message": str(index) + "x" * 50}
               for index, source in enumerate(("api", "web", "api", "job"))]
        sizes = [len(encode_record(record)) for record in log]
        capacity = sum(sizes[-2:])
        audit = self.directory / "audit_events.ndjson"
        audit.write_bytes(b"outside the archive")

        with LogArchive(self.directory, capacity, 100) as archive:
            for record in log:
                archive.append(record)
                self.assertLessEqual(archive.usage_bytes, capacity)
                self.assertEqual(archive.usage_bytes, self.physical_length())

        self.assertEqual(read_records(self.directory), log[-2:])
        self.assertEqual(audit.read_bytes(), b"outside the archive")

    def test_active_segment_counts_and_accepts_next_record_at_capacity(self):
        first = {"message": "o" * 60}
        second = {"message": "n" * 45}
        capacity = len(encode_record(first))
        with LogArchive(self.directory, capacity, capacity) as archive:
            archive.append(first)
            self.assertEqual(archive.usage_bytes, capacity)
            archive.append(second)
            self.assertEqual(archive.usage_bytes, len(encode_record(second)))

        self.assertEqual(read_records(self.directory), [second])

    def test_reopen_repairs_partial_tail_and_retains_sequence_order(self):
        old = {"message": "x" * 70}
        recent = {"message": "y" * 70}
        following = {"message": "z" * 70}
        with LogArchive(self.directory, 180, 100) as archive:
            archive.append(old)
            archive.append(recent)

        original_paths = segments(self.directory)
        with original_paths[-1].open("ab") as file:
            file.write(b'{"message":"partial')

        with LogArchive(self.directory, 180, 100) as archive:
            self.assertEqual(read_records(self.directory), [old, recent])
            self.assertEqual(archive.usage_bytes, self.physical_length())
            archive.append(following)

        self.assertEqual(read_records(self.directory), [recent, following])
        self.assertGreater(segments(self.directory)[-1].name, original_paths[-1].name)

    def test_oversized_record_preserves_valid_utf8_and_marks_truncation(self):
        payload = "海🌊\t\"" * 500
        with LogArchive(self.directory, 200, 100) as archive:
            archive.append({"source": "api", "message": payload})
            self.assertLessEqual(archive.usage_bytes, 100)

        record, = read_records(self.directory)
        self.assertEqual(record["source"], "api")
        self.assertTrue(record["truncated"])
        self.assertTrue(record["message"])
        self.assertTrue(payload.startswith(record["message"]))

    def test_directory_has_one_writer_and_concurrent_append_stays_bounded(self):
        with LogArchive(self.directory, 832, 64) as archive:
            with self.assertRaises(RuntimeError):
                LogArchive(self.directory, 832, 64)
            with ThreadPoolExecutor(max_workers=4) as tasks:
                list(tasks.map(lambda index: archive.append({"message": str(index) * 10}), range(400)))
            self.assertLessEqual(archive.usage_bytes, 832)
            self.assertEqual(archive.usage_bytes, self.physical_length())
            archive.append({"message": "latest"})

        self.assertEqual(read_records(self.directory)[-1], {"message": "latest"})

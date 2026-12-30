"""
Local unit tests for Harry's Mini Drive backend API.

Uses Python's built-in unittest + mocks so you can test every endpoint
locally without connecting to real AWS S3 or RDS MySQL.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import io
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

# Ensure backend/ is importable when running tests from the repo root
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))

import app as backend  # noqa: E402
from pymysql.err import OperationalError  # noqa: E402


class FakeDB:
    """Minimal in-memory mock for a PyMySQL connection and cursor."""

    def __init__(self, rows=None, fail_on_insert=False):
        self.rows = list(rows or [])
        self.next_id = max((r["id"] for r in self.rows), default=0) + 1
        self.fail_on_insert = fail_on_insert
        self.executed = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return _FakeCursor(self)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


class _FakeCursor:
    def __init__(self, db):
        self.db = db
        self.lastrowid = None
        self._result = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split()).upper()
        self.db.executed.append((sql, params))

        if normalized == "SELECT 1":
            self._result = {"1": 1}
            return

        if normalized.startswith("SELECT ID, ORIGINAL_NAME, SIZE_BYTES"):
            self._result = sorted(
                self.db.rows,
                key=lambda r: (r["uploaded_at"], r["id"]),
                reverse=True,
            )
            return

        if normalized.startswith("SELECT ID, ORIGINAL_NAME, S3_KEY"):
            file_id = params[0]
            self._result = next((r for r in self.db.rows if r["id"] == file_id), None)
            return

        if normalized.startswith("INSERT INTO FILES"):
            if self.db.fail_on_insert:
                raise OperationalError(2006, "Simulated DB failure")
            original_name, s3_key, size_bytes, content_type, uploaded_at = params
            row = {
                "id": self.db.next_id,
                "original_name": original_name,
                "s3_key": s3_key,
                "size_bytes": size_bytes,
                "content_type": content_type,
                "uploaded_at": uploaded_at,
            }
            self.db.rows.append(row)
            self.lastrowid = self.db.next_id
            self.db.next_id += 1
            return

        if normalized.startswith("DELETE FROM FILES WHERE ID = %S"):
            file_id = params[0]
            self.db.rows = [r for r in self.db.rows if r["id"] != file_id]
            return

        raise AssertionError(f"Unexpected SQL in test mock: {sql}")

    def fetchone(self):
        return self._result

    def fetchall(self):
        return self._result


class TestHarrysMiniDriveAPI(unittest.TestCase):
    def setUp(self):
        os.environ.update(
            {
                "DB_HOST": "localhost",
                "DB_USER": "testuser",
                "DB_PASSWORD": "testpassword",
                "DB_NAME": "harrys_mini_drive",
                "S3_BUCKET": "harrys-mini-drive-test-bucket",
                "AWS_REGION": "ap-south-1",
            }
        )
        backend.app.config["TESTING"] = True
        self.client = backend.app.test_client()
        self.mock_s3 = MagicMock()
        self.mock_s3.generate_presigned_url.return_value = (
            "https://harrys-mini-drive-test-bucket.s3.ap-south-1.amazonaws.com/uploads/abc.txt?X-Amz-Signature=demo"
        )

    def test_health_ok(self):
        db = FakeDB()
        with patch.object(backend, "get_db_connection", return_value=db):
            res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json(), {"status": "ok", "database": "connected"})
        self.assertTrue(db.closed)

    def test_health_db_down_returns_503(self):
        with patch.object(backend, "get_db_connection", side_effect=OperationalError(2003, "Cannot connect")):
            res = self.client.get("/health")
        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.get_json()["status"], "error")

    def test_list_files_newest_first(self):
        older = {
            "id": 1,
            "original_name": "first.txt",
            "s3_key": "uploads/111.txt",
            "size_bytes": 12,
            "content_type": "text/plain",
            "uploaded_at": datetime(2026, 12, 30, 6, 0, 0, tzinfo=timezone.utc),
        }
        newer = {
            "id": 2,
            "original_name": "second.pdf",
            "s3_key": "uploads/222.pdf",
            "size_bytes": 2048,
            "content_type": "application/pdf",
            "uploaded_at": datetime(2026, 12, 30, 7, 0, 0, tzinfo=timezone.utc),
        }
        db = FakeDB(rows=[older, newer])
        with patch.object(backend, "get_db_connection", return_value=db):
            res = self.client.get("/api/files")
        self.assertEqual(res.status_code, 200)
        files = res.get_json()["files"]
        self.assertEqual([f["original_name"] for f in files], ["second.pdf", "first.txt"])
        self.assertNotIn("s3_key", files[0])

    def test_upload_success_and_duplicate_names_get_unique_keys(self):
        db = FakeDB()
        with patch.object(backend, "get_db_connection", return_value=db), \
             patch.object(backend, "get_s3_client", return_value=self.mock_s3):
            res1 = self.client.post(
                "/api/files",
                data={"file": (io.BytesIO(b"hello world"), "notes.txt")},
                content_type="multipart/form-data",
            )
            res2 = self.client.post(
                "/api/files",
                data={"file": (io.BytesIO(b"updated world"), "notes.txt")},
                content_type="multipart/form-data",
            )

        self.assertEqual(res1.status_code, 201)
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(len(db.rows), 2)
        self.assertNotEqual(db.rows[0]["s3_key"], db.rows[1]["s3_key"])
        self.assertTrue(db.committed)

    def test_upload_rejects_missing_empty_and_oversized_files(self):
        res_missing = self.client.post("/api/files", data={}, content_type="multipart/form-data")
        self.assertEqual(res_missing.status_code, 400)

        res_empty = self.client.post(
            "/api/files",
            data={"file": (io.BytesIO(b""), "empty.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res_empty.status_code, 400)

        too_big = b"x" * (backend.MAX_FILE_SIZE_BYTES + 1)
        res_big = self.client.post(
            "/api/files",
            data={"file": (io.BytesIO(too_big), "big.bin")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res_big.status_code, 413)

    def test_upload_cleans_up_s3_if_db_insert_fails(self):
        db = FakeDB(fail_on_insert=True)
        with patch.object(backend, "get_db_connection", return_value=db), \
             patch.object(backend, "get_s3_client", return_value=self.mock_s3):
            res = self.client.post(
                "/api/files",
                data={"file": (io.BytesIO(b"some data"), "report.pdf")},
                content_type="multipart/form-data",
            )

        self.assertEqual(res.status_code, 500)
        self.assertTrue(db.rolled_back)
        self.mock_s3.put_object.assert_called_once()
        self.mock_s3.delete_object.assert_called_once()

    def test_download_returns_presigned_url_with_original_filename(self):
        row = {
            "id": 7,
            "original_name": "my report (final).pdf",
            "s3_key": "uploads/unique123.pdf",
            "size_bytes": 512,
            "content_type": "application/pdf",
            "uploaded_at": datetime(2026, 12, 30, 7, 0, 0, tzinfo=timezone.utc),
        }
        db = FakeDB(rows=[row])
        with patch.object(backend, "get_db_connection", return_value=db), \
             patch.object(backend, "get_s3_client", return_value=self.mock_s3):
            res = self.client.get("/api/files/7/download")

        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["filename"], "my report (final).pdf")
        self.assertIn("download_url", body)

        call_kwargs = self.mock_s3.generate_presigned_url.call_args.kwargs
        self.assertEqual(call_kwargs["ClientMethod"], "get_object")
        self.assertIn("attachment;", call_kwargs["Params"]["ResponseContentDisposition"])
        self.assertIn("my report (final).pdf", call_kwargs["Params"]["ResponseContentDisposition"])

    def test_share_returns_10_minute_presigned_url(self):
        row = {
            "id": 3,
            "original_name": "demo.png",
            "s3_key": "uploads/img123.png",
            "size_bytes": 1024,
            "content_type": "image/png",
            "uploaded_at": datetime(2026, 12, 30, 7, 0, 0, tzinfo=timezone.utc),
        }
        db = FakeDB(rows=[row])
        with patch.object(backend, "get_db_connection", return_value=db), \
             patch.object(backend, "get_s3_client", return_value=self.mock_s3):
            res = self.client.post("/api/files/3/share")

        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["expires_in"], 600)
        self.assertIn("share_url", body)
        self.assertTrue(body["expires_at"].endswith("Z"))
        self.assertEqual(self.mock_s3.generate_presigned_url.call_args.kwargs["ExpiresIn"], 600)

    def test_delete_removes_from_s3_and_db(self):
        row = {
            "id": 9,
            "original_name": "old.txt",
            "s3_key": "uploads/old999.txt",
            "size_bytes": 50,
            "content_type": "text/plain",
            "uploaded_at": datetime(2026, 12, 30, 7, 0, 0, tzinfo=timezone.utc),
        }
        db = FakeDB(rows=[row])
        with patch.object(backend, "get_db_connection", return_value=db), \
             patch.object(backend, "get_s3_client", return_value=self.mock_s3):
            res = self.client.delete("/api/files/9")

        self.assertEqual(res.status_code, 200)
        self.mock_s3.delete_object.assert_called_once_with(
            Bucket="harrys-mini-drive-test-bucket",
            Key="uploads/old999.txt",
        )
        self.assertEqual(len(db.rows), 0)
        self.assertTrue(db.committed)

    def test_missing_file_returns_404_json(self):
        db = FakeDB()
        with patch.object(backend, "get_db_connection", return_value=db):
            self.assertEqual(self.client.get("/api/files/999/download").status_code, 404)
            self.assertEqual(self.client.post("/api/files/999/share").status_code, 404)
            self.assertEqual(self.client.delete("/api/files/999").status_code, 404)

    def test_unknown_route_returns_404_json(self):
        res = self.client.get("/api/does-not-exist")
        self.assertEqual(res.status_code, 404)
        self.assertIn("error", res.get_json())


if __name__ == "__main__":
    unittest.main()

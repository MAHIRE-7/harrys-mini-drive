"""
Harry's Mini Drive - Backend API (Flask + PyMySQL + boto3)

Runs behind Nginx on the backend EC2 instance (Gunicorn on port 3000).
- Stores file bytes in a private S3 bucket (using the EC2 IAM role).
- Stores file metadata in RDS MySQL (using parameterized SQL queries).
- Serves download and 10-minute share links as SigV4 regional presigned URLs.
"""

import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import boto3
import pymysql
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, jsonify, request
from pymysql.err import MySQLError

# ---------------------------------------------------------------------------
# Configuration (all secrets and AWS settings come from environment variables)
# ---------------------------------------------------------------------------
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024          # Strict 10 MB file limit
MULTIPART_OVERHEAD_BYTES = 1 * 1024 * 1024      # 1 MB buffer for HTTP form headers
DOWNLOAD_URL_EXPIRES_SECONDS = 300              # 5 minutes for direct downloads
SHARE_URL_EXPIRES_SECONDS = 600                 # 10 minutes for share links

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("harrys-mini-drive")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE_BYTES + MULTIPART_OVERHEAD_BYTES

# Simple cache for the boto3 S3 client keyed by region
_s3_client_cache = {}


def get_config():
    """Read runtime settings from environment variables."""
    return {
        "db_host": os.environ.get("DB_HOST", "").strip(),
        "db_user": os.environ.get("DB_USER", "").strip(),
        "db_password": os.environ.get("DB_PASSWORD", ""),
        "db_name": os.environ.get("DB_NAME", "harrys_mini_drive").strip(),
        "s3_bucket": os.environ.get("S3_BUCKET", "").strip(),
        "aws_region": os.environ.get("AWS_REGION", "ap-south-1").strip() or "ap-south-1",
    }


def get_db_connection():
    """Open a short-lived MySQL connection returning rows as dictionaries."""
    cfg = get_config()
    if not cfg["db_host"] or not cfg["db_user"] or not cfg["db_name"]:
        raise RuntimeError("Missing DB_HOST, DB_USER, or DB_NAME environment variable.")

    return pymysql.connect(
        host=cfg["db_host"],
        user=cfg["db_user"],
        password=cfg["db_password"],
        database=cfg["db_name"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
        autocommit=False,
    )


def get_s3_client():
    """
    Create (or reuse) an S3 client configured for:
    - AWS SigV4 signing
    - Regional S3 endpoint (avoids redirect errors in ap-south-1)
    - Default IAM credential chain (EC2 IAM role, never hardcoded keys)
    """
    region = get_config()["aws_region"]
    if region not in _s3_client_cache:
        endpoint_url = f"https://s3.{region}.amazonaws.com"
        s3_config = Config(
            region_name=region,
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
        )
        _s3_client_cache[region] = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url,
            config=s3_config,
        )
    return _s3_client_cache[region]


def get_s3_bucket():
    """Return the configured S3 bucket name or raise if missing."""
    bucket = get_config()["s3_bucket"]
    if not bucket:
        raise RuntimeError("Missing S3_BUCKET environment variable.")
    return bucket


# ---------------------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------------------
def sanitize_original_name(raw_name):
    """Strip directory paths and control characters while keeping readable names."""
    # Handle both Linux (/) and Windows (\) path separators
    name = (raw_name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    if not name:
        return "file"

    # Keep the column limit (255 chars) while preserving the file extension
    if len(name) > 255:
        root, ext = os.path.splitext(name)
        ext = ext[:32]
        name = root[: 255 - len(ext)] + ext
    return name


def build_s3_key(original_name):
    """Generate a unique S3 key so identical file names never overwrite each other."""
    _, ext = os.path.splitext(original_name)
    # Keep only safe extension characters (e.g. .pdf, .png, .tar)
    safe_ext = re.sub(r"[^A-Za-z0-9.]", "", ext.lower())[:16]
    if safe_ext and not safe_ext.startswith("."):
        safe_ext = f".{safe_ext}"
    return f"uploads/{uuid.uuid4().hex}{safe_ext}"


def build_content_disposition(original_name):
    """
    Force browsers to download the file using its original name.
    Uses both an ASCII fallback and RFC 5987 UTF-8 filename* encoding.
    """
    ascii_fallback = (
        original_name.encode("ascii", "ignore")
        .decode("ascii")
        .replace('"', "")
        .replace("\\", "")
        .strip()
        or "file"
    )
    utf8_encoded = quote(original_name, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"


def format_utc_iso(value):
    """Format a datetime value from MySQL or Python as an ISO-8601 UTC string."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        else:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat().replace("+00:00", "Z")
    return str(value)


def serialize_file_row(row):
    """Convert a database row into the public JSON shape returned by the API."""
    return {
        "id": row["id"],
        "original_name": row["original_name"],
        "size_bytes": int(row["size_bytes"]),
        "content_type": row["content_type"],
        "uploaded_at": format_utc_iso(row["uploaded_at"]),
    }


def fetch_file_by_id(conn, file_id):
    """Look up a single file record by primary key."""
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, original_name, s3_key, size_bytes, content_type, uploaded_at
            FROM files
            WHERE id = %s
            """,
            (file_id,),
        )
        return cursor.fetchone()


def create_presigned_download_url(s3_key, original_name, expires_in):
    """Generate a temporary SigV4 GET URL that saves with the original filename."""
    s3 = get_s3_client()
    bucket = get_s3_bucket()
    return s3.generate_presigned_url(
        ClientMethod="get_object",
        Params={
            "Bucket": bucket,
            "Key": s3_key,
            "ResponseContentDisposition": build_content_disposition(original_name),
        },
        ExpiresIn=expires_in,
    )


def get_uploaded_file_size(file_storage):
    """Measure the exact byte size of an uploaded file stream and rewind it."""
    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    return size


# ---------------------------------------------------------------------------
# JSON Error Handlers (never return HTML error pages from the API)
# ---------------------------------------------------------------------------
@app.errorhandler(400)
def handle_bad_request(error):
    return jsonify({"error": "Bad request."}), 400


@app.errorhandler(404)
def handle_not_found(error):
    return jsonify({"error": "Endpoint not found."}), 404


@app.errorhandler(405)
def handle_method_not_allowed(error):
    return jsonify({"error": "Method not allowed."}), 405


@app.errorhandler(413)
def handle_file_too_large(error):
    return jsonify({"error": "File is too large. Maximum allowed size is 10 MB."}), 413


@app.errorhandler(500)
def handle_internal_error(error):
    return jsonify({"error": "Internal server error."}), 500


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------
@app.get("/health")
def health_check():
    """Health endpoint for the ALB target group and quick troubleshooting."""
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return jsonify({"status": "ok", "database": "connected"}), 200
    except (MySQLError, RuntimeError, OSError) as exc:
        logger.error("Health check failed: %s", exc)
        return jsonify({"status": "error", "database": "disconnected"}), 503
    finally:
        if conn is not None:
            conn.close()


@app.get("/api/files")
def list_files():
    """Return all uploaded files, newest first."""
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, original_name, size_bytes, content_type, uploaded_at
                FROM files
                ORDER BY uploaded_at DESC, id DESC
                """
            )
            rows = cursor.fetchall()
        return jsonify({"files": [serialize_file_row(row) for row in rows]}), 200
    except (MySQLError, RuntimeError, OSError) as exc:
        logger.exception("Failed to list files: %s", exc)
        return jsonify({"error": "Could not load files from the database."}), 500
    finally:
        if conn is not None:
            conn.close()


@app.post("/api/files")
def upload_file():
    """Upload a file (max 10 MB) to S3 and save its metadata in MySQL."""
    if "file" not in request.files:
        return jsonify({"error": "Please select a file to upload."}), 400

    uploaded = request.files["file"]
    if not uploaded or not (uploaded.filename or "").strip():
        return jsonify({"error": "Please select a file to upload."}), 400

    original_name = sanitize_original_name(uploaded.filename)
    size_bytes = get_uploaded_file_size(uploaded)

    if size_bytes == 0:
        return jsonify({"error": "Empty files cannot be uploaded."}), 400

    if size_bytes > MAX_FILE_SIZE_BYTES:
        return jsonify({"error": "File is too large. Maximum allowed size is 10 MB."}), 413

    content_type = (uploaded.mimetype or "application/octet-stream").strip()[:255]
    s3_key = build_s3_key(original_name)
    uploaded_at = datetime.now(timezone.utc).replace(tzinfo=None)

    # 1) Upload the file bytes to private S3
    try:
        bucket = get_s3_bucket()
        s3 = get_s3_client()
        s3.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=uploaded.stream,
            ContentType=content_type,
        )
    except (BotoCoreError, ClientError, RuntimeError) as exc:
        logger.exception("S3 upload failed for %s: %s", s3_key, exc)
        return jsonify({"error": "Could not upload file to storage."}), 500

    # 2) Save metadata in RDS MySQL (clean up S3 object if DB insert fails)
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO files (original_name, s3_key, size_bytes, content_type, uploaded_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (original_name, s3_key, size_bytes, content_type, uploaded_at),
            )
            file_id = cursor.lastrowid
        conn.commit()
    except (MySQLError, RuntimeError, OSError) as exc:
        logger.exception("DB insert failed for %s: %s", s3_key, exc)
        if conn is not None:
            conn.rollback()
        # Best-effort cleanup so no orphan file is left behind in S3
        try:
            get_s3_client().delete_object(Bucket=get_s3_bucket(), Key=s3_key)
        except (BotoCoreError, ClientError, RuntimeError) as cleanup_exc:
            logger.error("Failed to clean up S3 object %s: %s", s3_key, cleanup_exc)
        return jsonify({"error": "Could not save file details to the database."}), 500
    finally:
        if conn is not None:
            conn.close()

    return jsonify(
        {
            "message": "File uploaded successfully.",
            "file": {
                "id": file_id,
                "original_name": original_name,
                "size_bytes": size_bytes,
                "content_type": content_type,
                "uploaded_at": format_utc_iso(uploaded_at),
            },
        }
    ), 201


@app.get("/api/files/<int:file_id>/download")
def download_file(file_id):
    """Return a short-lived presigned URL to download the file with its original name."""
    conn = None
    try:
        conn = get_db_connection()
        record = fetch_file_by_id(conn, file_id)
        if not record:
            return jsonify({"error": "File not found."}), 404

        download_url = create_presigned_download_url(
            record["s3_key"],
            record["original_name"],
            DOWNLOAD_URL_EXPIRES_SECONDS,
        )
        return jsonify(
            {
                "id": record["id"],
                "filename": record["original_name"],
                "download_url": download_url,
                "expires_in": DOWNLOAD_URL_EXPIRES_SECONDS,
            }
        ), 200
    except (BotoCoreError, ClientError, MySQLError, RuntimeError, OSError) as exc:
        logger.exception("Failed to generate download URL for id=%s: %s", file_id, exc)
        return jsonify({"error": "Could not create download link."}), 500
    finally:
        if conn is not None:
            conn.close()


@app.post("/api/files/<int:file_id>/share")
def share_file(file_id):
    """Create a presigned share link valid for 10 minutes."""
    conn = None
    try:
        conn = get_db_connection()
        record = fetch_file_by_id(conn, file_id)
        if not record:
            return jsonify({"error": "File not found."}), 404

        share_url = create_presigned_download_url(
            record["s3_key"],
            record["original_name"],
            SHARE_URL_EXPIRES_SECONDS,
        )
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=SHARE_URL_EXPIRES_SECONDS)
        return jsonify(
            {
                "id": record["id"],
                "filename": record["original_name"],
                "share_url": share_url,
                "expires_in": SHARE_URL_EXPIRES_SECONDS,
                "expires_at": format_utc_iso(expires_at),
            }
        ), 200
    except (BotoCoreError, ClientError, MySQLError, RuntimeError, OSError) as exc:
        logger.exception("Failed to generate share link for id=%s: %s", file_id, exc)
        return jsonify({"error": "Could not create share link."}), 500
    finally:
        if conn is not None:
            conn.close()


@app.delete("/api/files/<int:file_id>")
def delete_file(file_id):
    """Delete a file from both S3 and MySQL."""
    conn = None
    try:
        conn = get_db_connection()
        record = fetch_file_by_id(conn, file_id)
        if not record:
            return jsonify({"error": "File not found."}), 404

        # 1) Remove the object from S3 first
        get_s3_client().delete_object(Bucket=get_s3_bucket(), Key=record["s3_key"])

        # 2) Remove metadata row from MySQL
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM files WHERE id = %s", (file_id,))
        conn.commit()

        return jsonify(
            {
                "message": "File deleted successfully.",
                "id": file_id,
                "filename": record["original_name"],
            }
        ), 200
    except (BotoCoreError, ClientError, MySQLError, RuntimeError, OSError) as exc:
        logger.exception("Failed to delete file id=%s: %s", file_id, exc)
        if conn is not None:
            conn.rollback()
        return jsonify({"error": "Could not delete file."}), 500
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    # Local development server only. In production, Gunicorn imports "backend.app:app" or "app:app".
    app.run(host="0.0.0.0", port=3000, debug=False)

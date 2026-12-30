-- Harry's Mini Drive - Database Schema
-- Creates the database and the "files" metadata table.
-- Actual file bytes live in Amazon S3; MySQL only stores info about each file.

CREATE DATABASE IF NOT EXISTS harrys_mini_drive
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE harrys_mini_drive;

CREATE TABLE IF NOT EXISTS files (
  id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  original_name VARCHAR(255) NOT NULL,
  s3_key VARCHAR(512) NOT NULL,
  size_bytes BIGINT UNSIGNED NOT NULL,
  content_type VARCHAR(255) NOT NULL DEFAULT 'application/octet-stream',
  uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_files_s3_key (s3_key),
  KEY idx_files_uploaded_at (uploaded_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

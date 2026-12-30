/*
 * Harry's Mini Drive - Frontend Logic (plain JavaScript, no frameworks)
 * Security note: All file names and server text are rendered with textContent,
 * never innerHTML, to prevent XSS attacks.
 */

(function () {
  "use strict";

  const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024; // 10 MB

  // DOM elements
  const alertBox = document.getElementById("alert-box");
  const alertText = document.getElementById("alert-text");
  const alertClose = document.getElementById("alert-close");

  const uploadForm = document.getElementById("upload-form");
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("file-input");
  const selectedFileLabel = document.getElementById("selected-file-label");
  const uploadBtn = document.getElementById("upload-btn");
  const clearBtn = document.getElementById("clear-btn");

  const progressWrapper = document.getElementById("progress-wrapper");
  const progressLabel = document.getElementById("progress-label");
  const progressPercent = document.getElementById("progress-percent");
  const progressTrack = document.getElementById("progress-track");
  const progressBar = document.getElementById("progress-bar");

  const fileCount = document.getElementById("file-count");
  const refreshBtn = document.getElementById("refresh-btn");
  const loadingState = document.getElementById("loading-state");
  const emptyState = document.getElementById("empty-state");
  const tableWrapper = document.getElementById("files-table-wrapper");
  const filesTbody = document.getElementById("files-tbody");

  const shareModal = document.getElementById("share-modal");
  const shareFilename = document.getElementById("share-filename");
  const shareExpiry = document.getElementById("share-expiry");
  const shareUrlInput = document.getElementById("share-url-input");
  const copyLinkBtn = document.getElementById("copy-link-btn");
  const copyStatus = document.getElementById("copy-status");
  const shareCloseBtn = document.getElementById("share-close-btn");
  const shareCloseX = document.getElementById("share-close-x");

  const deleteModal = document.getElementById("delete-modal");
  const deleteFilename = document.getElementById("delete-filename");
  const deleteCancelBtn = document.getElementById("delete-cancel-btn");
  const deleteConfirmBtn = document.getElementById("delete-confirm-btn");
  const deleteCloseX = document.getElementById("delete-close-x");

  let selectedFile = null;
  let pendingDeleteFile = null;
  let isUploading = false;
  let alertTimer = null;

  // -------------------------------------------------------------------------
  // Formatting & UI helpers
  // -------------------------------------------------------------------------
  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
    if (bytes === 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    const value = bytes / Math.pow(1024, index);
    return (index === 0 ? value.toFixed(0) : value.toFixed(value >= 100 ? 0 : 1)) + " " + units[index];
  }

  function formatDate(isoString) {
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return isoString || "Unknown";
    return date.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function showAlert(message, type) {
    if (alertTimer) {
      clearTimeout(alertTimer);
      alertTimer = null;
    }
    alertText.textContent = message;
    alertBox.className = "alert " + (type === "error" ? "alert-error" : "alert-success");
    alertBox.setAttribute("role", type === "error" ? "alert" : "status");

    if (type !== "error") {
      alertTimer = setTimeout(hideAlert, 5000);
    }
  }

  function hideAlert() {
    if (alertTimer) {
      clearTimeout(alertTimer);
      alertTimer = null;
    }
    alertBox.classList.add("hidden");
  }

  function setProgress(percent, label) {
    const clamped = Math.max(0, Math.min(100, Math.round(percent)));
    progressBar.style.width = clamped + "%";
    progressPercent.textContent = clamped + "%";
    progressTrack.setAttribute("aria-valuenow", String(clamped));
    if (label) {
      progressLabel.textContent = label;
    }
  }

  async function parseJsonSafe(response) {
    try {
      return await response.json();
    } catch {
      return {};
    }
  }

  // -------------------------------------------------------------------------
  // File selection & validation
  // -------------------------------------------------------------------------
  function selectFile(file) {
    if (!file) {
      clearSelection();
      return;
    }

    if (file.size === 0) {
      clearSelection();
      showAlert("Empty files (0 bytes) cannot be uploaded.", "error");
      return;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      clearSelection();
      showAlert("File is too large (" + formatBytes(file.size) + "). Maximum allowed size is 10 MB.", "error");
      return;
    }

    selectedFile = file;
    selectedFileLabel.textContent = "Selected: " + file.name + " (" + formatBytes(file.size) + ")";
    selectedFileLabel.classList.add("has-file");
    uploadBtn.disabled = false;
    clearBtn.classList.remove("hidden");
    hideAlert();
  }

  function clearSelection() {
    selectedFile = null;
    fileInput.value = "";
    selectedFileLabel.textContent = "No file selected (maximum 10 MB)";
    selectedFileLabel.classList.remove("has-file");
    uploadBtn.disabled = true;
    clearBtn.classList.add("hidden");
  }

  // -------------------------------------------------------------------------
  // Upload with real progress bar (XMLHttpRequest)
  // -------------------------------------------------------------------------
  function handleUpload(event) {
    event.preventDefault();
    if (isUploading) return;

    if (!selectedFile) {
      showAlert("Please choose a file first.", "error");
      return;
    }

    if (selectedFile.size > MAX_FILE_SIZE_BYTES) {
      showAlert("File is too large. Maximum allowed size is 10 MB.", "error");
      return;
    }

    isUploading = true;
    uploadBtn.disabled = true;
    clearBtn.classList.add("hidden");
    progressWrapper.classList.remove("hidden");
    setProgress(0, "Uploading...");

    const formData = new FormData();
    formData.append("file", selectedFile);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/files", true);

    xhr.upload.onprogress = function (progressEvent) {
      if (progressEvent.lengthComputable) {
        const percent = (progressEvent.loaded / progressEvent.total) * 100;
        setProgress(percent, percent >= 100 ? "Saving file..." : "Uploading...");
      }
    };

    xhr.onload = function () {
      isUploading = false;
      progressWrapper.classList.add("hidden");

      let payload = {};
      try {
        payload = JSON.parse(xhr.responseText || "{}");
      } catch {
        payload = {};
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        const uploadedName = (payload.file && payload.file.original_name) || selectedFile.name;
        clearSelection();
        showAlert('Uploaded "' + uploadedName + '" successfully.', "success");
        loadFiles();
      } else {
        uploadBtn.disabled = !selectedFile;
        if (selectedFile) clearBtn.classList.remove("hidden");
        const message =
          payload.error ||
          (xhr.status === 413
            ? "File is too large. Maximum allowed size is 10 MB."
            : "Upload failed (HTTP " + xhr.status + ").");
        showAlert(message, "error");
      }
    };

    xhr.onerror = function () {
      isUploading = false;
      progressWrapper.classList.add("hidden");
      uploadBtn.disabled = !selectedFile;
      if (selectedFile) clearBtn.classList.remove("hidden");
      showAlert("Network error while uploading. Please try again.", "error");
    };

    xhr.send(formData);
  }

  // -------------------------------------------------------------------------
  // Load & render files (strictly using DOM APIs, never innerHTML)
  // -------------------------------------------------------------------------
  async function loadFiles() {
    loadingState.classList.remove("hidden");
    emptyState.classList.add("hidden");
    tableWrapper.classList.add("hidden");
    refreshBtn.disabled = true;

    try {
      const response = await fetch("/api/files", { cache: "no-store" });
      const data = await parseJsonSafe(response);

      if (!response.ok) {
        throw new Error(data.error || "Could not load files (HTTP " + response.status + ").");
      }

      const files = Array.isArray(data.files) ? data.files : [];
      renderFiles(files);
    } catch (error) {
      fileCount.textContent = "0";
      emptyState.classList.remove("hidden");
      showAlert(error.message || "Could not load files.", "error");
    } finally {
      loadingState.classList.add("hidden");
      refreshBtn.disabled = false;
    }
  }

  function renderFiles(files) {
    // Clear existing rows safely
    while (filesTbody.firstChild) {
      filesTbody.removeChild(filesTbody.firstChild);
    }

    fileCount.textContent = String(files.length);

    if (files.length === 0) {
      tableWrapper.classList.add("hidden");
      emptyState.classList.remove("hidden");
      return;
    }

    emptyState.classList.add("hidden");
    tableWrapper.classList.remove("hidden");

    files.forEach(function (file) {
      const row = document.createElement("tr");

      // File name (safe textContent)
      const nameCell = document.createElement("td");
      nameCell.className = "file-name-cell";
      nameCell.textContent = file.original_name;

      // File size
      const sizeCell = document.createElement("td");
      sizeCell.className = "file-meta-cell";
      sizeCell.textContent = formatBytes(Number(file.size_bytes));

      // Upload date
      const dateCell = document.createElement("td");
      dateCell.className = "file-meta-cell";
      dateCell.textContent = formatDate(file.uploaded_at);

      // Action buttons
      const actionsCell = document.createElement("td");
      const actionsWrap = document.createElement("div");
      actionsWrap.className = "row-actions";

      const downloadBtn = document.createElement("button");
      downloadBtn.type = "button";
      downloadBtn.className = "btn btn-secondary btn-sm";
      downloadBtn.textContent = "Download";
      downloadBtn.addEventListener("click", function () {
        handleDownload(file, downloadBtn);
      });

      const shareBtn = document.createElement("button");
      shareBtn.type = "button";
      shareBtn.className = "btn btn-secondary btn-sm";
      shareBtn.textContent = "Share";
      shareBtn.addEventListener("click", function () {
        handleShare(file, shareBtn);
      });

      const deleteBtn = document.createElement("button");
      deleteBtn.type = "button";
      deleteBtn.className = "btn btn-danger-outline btn-sm";
      deleteBtn.textContent = "Delete";
      deleteBtn.addEventListener("click", function () {
        openDeleteModal(file);
      });

      actionsWrap.appendChild(downloadBtn);
      actionsWrap.appendChild(shareBtn);
      actionsWrap.appendChild(deleteBtn);
      actionsCell.appendChild(actionsWrap);

      row.appendChild(nameCell);
      row.appendChild(sizeCell);
      row.appendChild(dateCell);
      row.appendChild(actionsCell);
      filesTbody.appendChild(row);
    });
  }

  // -------------------------------------------------------------------------
  // Download file via presigned URL
  // -------------------------------------------------------------------------
  async function handleDownload(file, button) {
    button.disabled = true;
    const originalText = button.textContent;
    button.textContent = "Preparing...";

    try {
      const response = await fetch("/api/files/" + encodeURIComponent(file.id) + "/download");
      const data = await parseJsonSafe(response);

      if (!response.ok || !data.download_url) {
        throw new Error(data.error || "Could not create download link.");
      }

      // Trigger browser download (S3 response sets Content-Disposition: attachment)
      const link = document.createElement("a");
      link.href = data.download_url;
      link.download = data.filename || file.original_name;
      link.style.display = "none";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);

      showAlert('Downloading "' + file.original_name + '".', "success");
    } catch (error) {
      showAlert(error.message || "Download failed.", "error");
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  }

  // -------------------------------------------------------------------------
  // Share link modal + Copy button (with plain HTTP fallback)
  // -------------------------------------------------------------------------
  async function handleShare(file, button) {
    button.disabled = true;
    const originalText = button.textContent;
    button.textContent = "Creating...";

    try {
      const response = await fetch("/api/files/" + encodeURIComponent(file.id) + "/share", {
        method: "POST",
      });
      const data = await parseJsonSafe(response);

      if (!response.ok || !data.share_url) {
        throw new Error(data.error || "Could not create share link.");
      }

      shareFilename.textContent = data.filename || file.original_name;
      shareUrlInput.value = data.share_url;
      copyStatus.classList.add("hidden");
      copyStatus.classList.remove("error");
      copyStatus.textContent = "";
      copyLinkBtn.textContent = "Copy";

      if (data.expires_at) {
        shareExpiry.textContent = "Valid for 10 minutes (expires " + formatDate(data.expires_at) + ").";
      } else {
        shareExpiry.textContent = "Valid for 10 minutes.";
      }

      shareModal.classList.remove("hidden");
      shareUrlInput.focus();
      shareUrlInput.select();
    } catch (error) {
      showAlert(error.message || "Could not create share link.", "error");
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  }

  function closeShareModal() {
    shareModal.classList.add("hidden");
    shareUrlInput.value = "";
  }

  function fallbackCopyText(text) {
    // Works over plain HTTP where navigator.clipboard is unavailable
    const temp = document.createElement("textarea");
    temp.value = text;
    temp.setAttribute("readonly", "");
    temp.style.position = "fixed";
    temp.style.top = "-9999px";
    temp.style.left = "-9999px";
    document.body.appendChild(temp);
    temp.focus();
    temp.select();
    temp.setSelectionRange(0, text.length);

    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    document.body.removeChild(temp);
    return copied;
  }

  async function copyShareLink() {
    const text = shareUrlInput.value;
    if (!text) return;

    let copied = false;

    // 1) Try modern Clipboard API (works on HTTPS and localhost)
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch {
        copied = false;
      }
    }

    // 2) Fallback for plain HTTP (e.g. ALB on port 80)
    if (!copied) {
      copied = fallbackCopyText(text);
    }

    copyStatus.classList.remove("hidden");
    if (copied) {
      copyStatus.classList.remove("error");
      copyStatus.textContent = "Link copied to clipboard!";
      copyLinkBtn.textContent = "Copied!";
      setTimeout(function () {
        copyLinkBtn.textContent = "Copy";
      }, 2000);
    } else {
      copyStatus.classList.add("error");
      copyStatus.textContent = "Auto-copy blocked. Select the link above and press Ctrl+C / Cmd+C.";
      shareUrlInput.focus();
      shareUrlInput.select();
    }
  }

  // -------------------------------------------------------------------------
  // Delete confirmation modal
  // -------------------------------------------------------------------------
  function openDeleteModal(file) {
    pendingDeleteFile = file;
    deleteFilename.textContent = file.original_name;
    deleteConfirmBtn.disabled = false;
    deleteConfirmBtn.textContent = "Delete File";
    deleteModal.classList.remove("hidden");
    deleteCancelBtn.focus();
  }

  function closeDeleteModal() {
    pendingDeleteFile = null;
    deleteModal.classList.add("hidden");
  }

  async function confirmDelete() {
    if (!pendingDeleteFile) return;

    const target = pendingDeleteFile;
    deleteConfirmBtn.disabled = true;
    deleteConfirmBtn.textContent = "Deleting...";

    try {
      const response = await fetch("/api/files/" + encodeURIComponent(target.id), {
        method: "DELETE",
      });
      const data = await parseJsonSafe(response);

      if (!response.ok) {
        throw new Error(data.error || "Could not delete file.");
      }

      closeDeleteModal();
      showAlert('Deleted "' + target.original_name + '".', "success");
      loadFiles();
    } catch (error) {
      closeDeleteModal();
      showAlert(error.message || "Delete failed.", "error");
    }
  }

  // -------------------------------------------------------------------------
  // Event listeners
  // -------------------------------------------------------------------------
  alertClose.addEventListener("click", hideAlert);
  uploadForm.addEventListener("submit", handleUpload);
  clearBtn.addEventListener("click", clearSelection);
  refreshBtn.addEventListener("click", loadFiles);

  fileInput.addEventListener("change", function () {
    selectFile(fileInput.files && fileInput.files[0]);
  });

  // Drag and drop support
  ["dragenter", "dragover"].forEach(function (eventName) {
    dropZone.addEventListener(eventName, function (event) {
      event.preventDefault();
      event.stopPropagation();
      dropZone.classList.add("drag-active");
    });
  });

  ["dragleave", "drop"].forEach(function (eventName) {
    dropZone.addEventListener(eventName, function (event) {
      event.preventDefault();
      event.stopPropagation();
      dropZone.classList.remove("drag-active");
    });
  });

  dropZone.addEventListener("drop", function (event) {
    const droppedFiles = event.dataTransfer && event.dataTransfer.files;
    if (droppedFiles && droppedFiles.length > 0) {
      selectFile(droppedFiles[0]);
    }
  });

  // Modal controls
  copyLinkBtn.addEventListener("click", copyShareLink);
  shareCloseBtn.addEventListener("click", closeShareModal);
  shareCloseX.addEventListener("click", closeShareModal);
  shareModal.addEventListener("click", function (event) {
    if (event.target === shareModal) closeShareModal();
  });

  deleteCancelBtn.addEventListener("click", closeDeleteModal);
  deleteCloseX.addEventListener("click", closeDeleteModal);
  deleteConfirmBtn.addEventListener("click", confirmDelete);
  deleteModal.addEventListener("click", function (event) {
    if (event.target === deleteModal) closeDeleteModal();
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      if (!shareModal.classList.contains("hidden")) closeShareModal();
      if (!deleteModal.classList.contains("hidden")) closeDeleteModal();
    }
  });

  // Initial load
  loadFiles();
})();

"""Read and write the project's processed files, either locally or in Azure Blob Storage.

The only module that knows WHERE files live. Everything else calls save_*/load_* with a
plain file name like "daily_metrics.csv".

Chosen by the STORAGE_BACKEND setting (in .env locally, app settings / secrets in the cloud):
    local (default) -> data/<folder>/<name>
    blob            -> <AZURE_STORAGE_CONTAINER>/<folder>/<name> in Azure
<folder> is "processed" unless given, e.g. "raw/daily" for archived NEMWEB files.
In blob mode a missing setting stops with a clear error (protection relay): the cloud app
must never quietly fall back to empty local files.

Check the connection (writes, reads and deletes a tiny test file):
    .\\.venv\\Scripts\\python.exe src\\storage.py
"""

import io
import logging
import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ROOT = PROJECT_ROOT / "data"
DEFAULT_FOLDER = "processed"

# Reads .env if present. Real environment variables (cloud settings) take priority.
load_dotenv(PROJECT_ROOT / ".env")
log = logging.getLogger("storage")
# The Azure SDK logs every HTTP request at INFO; keep only its warnings and errors.
logging.getLogger("azure").setLevel(logging.WARNING)


class StorageConfigError(RuntimeError):
    """Storage settings are missing or invalid."""


def backend():
    value = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    if value not in ("local", "blob"):
        raise StorageConfigError(f"STORAGE_BACKEND must be 'local' or 'blob', got {value!r}")
    return value


@lru_cache(maxsize=1)
def _container():
    """Connect to the Blob container once and reuse the connection."""
    from azure.storage.blob import BlobServiceClient   # only needed in blob mode

    connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").strip()
    container_name = os.getenv("AZURE_STORAGE_CONTAINER", "").strip()
    missing = [n for n, v in (("AZURE_STORAGE_CONNECTION_STRING", connection_string),
                              ("AZURE_STORAGE_CONTAINER", container_name)) if not v]
    if missing:
        raise StorageConfigError(f"STORAGE_BACKEND=blob but {', '.join(missing)} is not set (check .env)")
    container = BlobServiceClient.from_connection_string(connection_string).get_container_client(container_name)
    # Account and container names are not secret; the key is never logged.
    log.info("Storage: Azure Blob, account %s, container %s", container.account_name, container_name)
    return container


def describe(folder=DEFAULT_FOLDER):
    if backend() == "blob":
        c = _container()
        return f"Azure Blob ({c.account_name}/{c.container_name}/{folder}/)"
    return f"local folder ({LOCAL_ROOT / folder})"


def _blob_name(name, folder):
    return f"{folder}/{name}"


def _local_path(name, folder):
    return LOCAL_ROOT / folder / name


# ---------------------------------------------------------------------------
# Bytes and files: the two backends
# ---------------------------------------------------------------------------
def save_bytes(name, data, folder=DEFAULT_FOLDER):
    if backend() == "blob":
        _container().upload_blob(_blob_name(name, folder), data, overwrite=True)
    else:
        path = _local_path(name, folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    log.info("Saved %s/%s to %s (%d bytes)", folder, name, backend(), len(data))


def save_file(path, name, folder):
    """Upload a file from disk (streamed, so large files don't fill memory)."""
    path = Path(path)
    if backend() == "blob":
        with open(path, "rb") as f:
            _container().upload_blob(_blob_name(name, folder), f, overwrite=True, max_concurrency=4)
    else:
        target = _local_path(name, folder)
        if target.resolve() != path.resolve():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
    log.info("Saved %s/%s to %s (%.1f MB)", folder, name, backend(), path.stat().st_size / 1e6)


def load_bytes(name, folder=DEFAULT_FOLDER):
    if backend() == "blob":
        from azure.core.exceptions import ResourceNotFoundError
        try:
            return _container().download_blob(_blob_name(name, folder)).readall()
        except ResourceNotFoundError:
            raise FileNotFoundError(f"{name} not found in {describe(folder)}") from None
    path = _local_path(name, folder)
    if not path.exists():
        raise FileNotFoundError(f"{name} not found in {describe(folder)}")
    return path.read_bytes()


def exists(name, folder=DEFAULT_FOLDER):
    if backend() == "blob":
        return _container().get_blob_client(_blob_name(name, folder)).exists()
    return _local_path(name, folder).exists()


def delete(name, folder=DEFAULT_FOLDER):
    if backend() == "blob":
        _container().delete_blob(_blob_name(name, folder))
    else:
        _local_path(name, folder).unlink()


# ---------------------------------------------------------------------------
# Convenience: DataFrames as Parquet or CSV
# ---------------------------------------------------------------------------
def save_parquet(df, name):
    buffer = io.BytesIO()
    df.to_parquet(buffer, index=False)
    save_bytes(name, buffer.getvalue())


def load_parquet(name):
    return pd.read_parquet(io.BytesIO(load_bytes(name)))


def save_csv(df, name):
    save_bytes(name, df.to_csv(index=False).encode("utf-8"))


def load_csv(name):
    return pd.read_csv(io.BytesIO(load_bytes(name)))


# ---------------------------------------------------------------------------
# Connection check
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    log.info("Backend: %s -> %s", backend(), describe())
    test_name = "_healthcheck.txt"
    message = f"QLD Grid Pulse storage check {datetime.now(timezone.utc).isoformat()}".encode()
    save_bytes(test_name, message)
    assert load_bytes(test_name) == message, "read-back did not match what was written"
    delete(test_name)
    log.info("Storage check passed: wrote, read back and deleted %s", test_name)

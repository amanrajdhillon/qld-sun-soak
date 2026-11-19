"""Read and write the project's processed files, either locally or in Azure Blob Storage.

The only module that knows WHERE files live. Everything else calls save_*/load_* with a
plain file name like "daily_metrics.csv".

Chosen by the STORAGE_BACKEND setting (in .env locally, app settings / secrets in the cloud):
    local (default) -> data/processed/<name>
    blob            -> <AZURE_STORAGE_CONTAINER>/processed/<name> in Azure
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
LOCAL_DIR = PROJECT_ROOT / "data" / "processed"
BLOB_PREFIX = "processed/"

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


def describe():
    if backend() == "blob":
        c = _container()
        return f"Azure Blob ({c.account_name}/{c.container_name}/{BLOB_PREFIX})"
    return f"local folder ({LOCAL_DIR})"


# ---------------------------------------------------------------------------
# Bytes: the two backends
# ---------------------------------------------------------------------------
def save_bytes(name, data):
    if backend() == "blob":
        _container().upload_blob(BLOB_PREFIX + name, data, overwrite=True)
    else:
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        (LOCAL_DIR / name).write_bytes(data)
    log.info("Saved %s to %s (%d bytes)", name, backend(), len(data))


def load_bytes(name):
    if backend() == "blob":
        from azure.core.exceptions import ResourceNotFoundError
        try:
            return _container().download_blob(BLOB_PREFIX + name).readall()
        except ResourceNotFoundError:
            raise FileNotFoundError(f"{name} not found in {describe()}") from None
    path = LOCAL_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"{name} not found in {describe()}")
    return path.read_bytes()


def exists(name):
    if backend() == "blob":
        return _container().get_blob_client(BLOB_PREFIX + name).exists()
    return (LOCAL_DIR / name).exists()


def delete(name):
    if backend() == "blob":
        _container().delete_blob(BLOB_PREFIX + name)
    else:
        (LOCAL_DIR / name).unlink()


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

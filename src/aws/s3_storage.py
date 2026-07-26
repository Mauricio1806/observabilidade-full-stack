"""
Storage abstraction that transparently works on local FS or S3.
Callers use ``get_storage()`` and never touch boto3 directly.

Layout on S3:
    s3://{DATA_BUCKET}/{layer}/{filename}
Layout on local FS:
    ./data/{layer}/{filename}

Toggle via the ``STORAGE_BACKEND`` env var: 'local' (default) or 's3'.
"""

from __future__ import annotations

import io
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import pandas as pd

from src.observability.logger import get_logger

log = get_logger(__name__)


class Storage(Protocol):
    def write_parquet(self, df: pd.DataFrame, layer: str, name: str) -> str: ...
    def read_parquet(self, layer: str, name: str) -> pd.DataFrame: ...
    def write_json(self, obj: dict[str, Any], layer: str, name: str) -> str: ...
    def read_json(self, layer: str, name: str) -> dict[str, Any]: ...
    def list_(self, layer: str, prefix: str = "") -> list[str]: ...


# ---------------------------------------------------------------------------
# Local implementation
# ---------------------------------------------------------------------------
@dataclass
class LocalStorage:
    root: Path

    def _p(self, layer: str, name: str) -> Path:
        (self.root / layer).mkdir(parents=True, exist_ok=True)
        return self.root / layer / name

    def write_parquet(self, df: pd.DataFrame, layer: str, name: str) -> str:
        path = self._p(layer, name)
        df.to_parquet(path, index=False)
        return f"file://{path}"

    def read_parquet(self, layer: str, name: str) -> pd.DataFrame:
        return pd.read_parquet(self._p(layer, name))

    def write_json(self, obj: dict[str, Any], layer: str, name: str) -> str:
        path = self._p(layer, name)
        path.write_text(json.dumps(obj, indent=2, default=str))
        return f"file://{path}"

    def read_json(self, layer: str, name: str) -> dict[str, Any]:
        return json.loads(self._p(layer, name).read_text())

    def list_(self, layer: str, prefix: str = "") -> list[str]:
        d = self.root / layer
        if not d.exists():
            return []
        return sorted(p.name for p in d.iterdir() if p.name.startswith(prefix))


# ---------------------------------------------------------------------------
# S3 implementation
# ---------------------------------------------------------------------------
@dataclass
class S3Storage:
    bucket: str
    prefix: str = ""
    _client: Any = None

    def __post_init__(self):
        import boto3
        self._client = boto3.client("s3")

    def _key(self, layer: str, name: str) -> str:
        base = f"{self.prefix.rstrip('/')}/{layer}/{name}" if self.prefix else f"{layer}/{name}"
        return base.lstrip("/")

    def write_parquet(self, df: pd.DataFrame, layer: str, name: str) -> str:
        key = self._key(layer, name)
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        buf.seek(0)
        self._client.put_object(Bucket=self.bucket, Key=key, Body=buf.getvalue())
        uri = f"s3://{self.bucket}/{key}"
        log.info("storage.s3.write", extra={"uri": uri, "rows": len(df)})
        return uri

    def read_parquet(self, layer: str, name: str) -> pd.DataFrame:
        key = self._key(layer, name)
        obj = self._client.get_object(Bucket=self.bucket, Key=key)
        return pd.read_parquet(io.BytesIO(obj["Body"].read()))

    def write_json(self, obj: dict[str, Any], layer: str, name: str) -> str:
        key = self._key(layer, name)
        self._client.put_object(
            Bucket=self.bucket, Key=key,
            Body=json.dumps(obj, indent=2, default=str).encode("utf-8"),
            ContentType="application/json",
        )
        return f"s3://{self.bucket}/{key}"

    def read_json(self, layer: str, name: str) -> dict[str, Any]:
        key = self._key(layer, name)
        resp = self._client.get_object(Bucket=self.bucket, Key=key)
        return json.loads(resp["Body"].read())

    def list_(self, layer: str, prefix: str = "") -> list[str]:
        p = self._key(layer, prefix)
        resp = self._client.list_objects_v2(Bucket=self.bucket, Prefix=p)
        return sorted(
            obj["Key"].rsplit("/", 1)[-1] for obj in resp.get("Contents", [])
        )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------
def get_storage() -> Storage:
    backend = os.getenv("STORAGE_BACKEND", "local").lower()
    if backend == "s3":
        bucket = os.environ["DATA_BUCKET"]
        prefix = os.getenv("DATA_PREFIX", "observability-full-stack")
        log.info("storage.factory", extra={"backend": "s3", "bucket": bucket})
        return S3Storage(bucket=bucket, prefix=prefix)
    from src.config import DATA_DIR
    log.info("storage.factory", extra={"backend": "local", "root": str(DATA_DIR)})
    return LocalStorage(root=DATA_DIR)

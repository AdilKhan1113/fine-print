"""Small local embeddings. Text never leaves the machine to be embedded."""

from __future__ import annotations

import hashlib
import re
import tarfile
import tempfile
import threading
from pathlib import Path
from typing import Any, Protocol

import httpx
import numpy as np
from numpy.typing import NDArray

DIMENSIONS = 384
Vectors = NDArray[np.float32]

# all-MiniLM-L6-v2 (Apache-2.0) exported to ONNX, as published for the Chroma project.
URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
FILES = ("model.onnx", "tokenizer.json")


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> Vectors: ...


class HashEmbedder:
    """Word hashing. Good enough for tests, which then need no model file."""

    def embed(self, texts: list[str]) -> Vectors:
        out = np.zeros((len(texts), DIMENSIONS), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
                out[row, int.from_bytes(digest[:4]) % DIMENSIONS] += 1 if digest[4] % 2 else -1
        return _normalise(out)


def _normalise(vectors: Vectors) -> Vectors:
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.asarray(vectors / np.maximum(lengths, 1e-9), dtype=np.float32)


def download(folder: Path) -> None:
    """Fetch the model once and check it is byte for byte the file we expect."""
    if all((folder / f).exists() for f in FILES):
        return
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with tempfile.TemporaryFile() as archive:
        with httpx.stream("GET", URL, timeout=60) as reply:
            reply.raise_for_status()
            for part in reply.iter_bytes():
                digest.update(part)
                archive.write(part)
        if digest.hexdigest() != SHA256:
            raise RuntimeError("the embedding model download does not match its known checksum")
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode="r:gz") as tar:
            for member in tar:
                name = Path(member.name).name
                if member.isfile() and name in FILES and (source := tar.extractfile(member)):
                    (folder / name).write_bytes(source.read())


class MiniLM:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._lock = threading.Lock()
        self._session: Any = None
        self._tokenizer: Any = None
        self._shape: dict[str, Any] = {}

    def _load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            import onnxruntime
            from tokenizers import Padding, Tokenizer, Truncation

            download(self._folder)
            self._tokenizer = Tokenizer.from_file(str(self._folder / "tokenizer.json")).compile()
            self._shape = {"padding": Padding(), "truncation": Truncation(max_length=256)}
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = 2
            self._session = onnxruntime.InferenceSession(
                str(self._folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
            )

    def embed(self, texts: list[str]) -> Vectors:
        self._load()
        parts = [self._batch(texts[i : i + 32]) for i in range(0, len(texts), 32)]
        return np.concatenate(parts) if parts else np.zeros((0, DIMENSIONS), dtype=np.float32)

    def _batch(self, texts: list[str]) -> Vectors:
        encoded = self._tokenizer.encode_batch(texts, **self._shape)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        hidden = self._session.run(
            None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        )[0]
        weights = mask[..., None].astype(np.float32)
        return _normalise((hidden * weights).sum(axis=1) / np.maximum(weights.sum(axis=1), 1e-9))


def build_embedder(kind: str, models_dir: Path) -> Embedder:
    return HashEmbedder() if kind == "hash" else MiniLM(models_dir / "all-MiniLM-L6-v2")

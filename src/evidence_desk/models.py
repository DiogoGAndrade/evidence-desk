"""Small local ONNX models for embedding and reranking (CPU only)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Protocol

import numpy as np

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _session(model_path: Path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 8
    options.log_severity_level = 3
    return ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])


def _tokenizer(path: Path, max_length: int):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(path))
    tokenizer.enable_truncation(max_length=max_length)
    tokenizer.enable_padding()
    return tokenizer


def _feeds(session, encodings) -> dict[str, np.ndarray]:
    available = {
        "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
        "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
        "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
    }
    return {i.name: available[i.name] for i in session.get_inputs()}


class OnnxEmbedder:
    """bge-small-en-v1.5: CLS pooling followed by L2 normalisation."""

    def __init__(self, directory: Path, name: str = "BAAI/bge-small-en-v1.5") -> None:
        self.name = name
        self.session = _session(directory / "onnx" / "model.onnx")
        self.tokenizer = _tokenizer(directory / "tokenizer.json", 512)

    def embed(self, texts: list[str], batch_size: int = 16) -> np.ndarray:
        # Sorting by length keeps padding, and therefore CPU time, low.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        output = np.zeros((len(texts), 384), dtype=np.float32)
        for start in range(0, len(order), batch_size):
            batch = order[start : start + batch_size]
            encodings = self.tokenizer.encode_batch([texts[i] for i in batch])
            hidden = self.session.run(None, _feeds(self.session, encodings))[0]
            vectors = hidden[:, 0]
            vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
            output[batch] = vectors.astype(np.float32)
        return output

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([QUERY_PREFIX + text])[0]


class HashEmbedder:
    """Deterministic bag-of-words vectors for tests and CI. Not a semantic model."""

    name = "hash-test-embedder"
    dimension = 256

    def embed(self, texts: list[str]) -> np.ndarray:
        output = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in re.findall(r"[a-z0-9_]+", text.lower()):
                slot = int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dimension
                output[row, slot] += 1.0
        norms = np.linalg.norm(output, axis=1, keepdims=True)
        return output / np.where(norms == 0, 1, norms)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class OnnxReranker:
    """ms-marco-MiniLM-L6-v2 cross-encoder. Scores are logits, not probabilities."""

    def __init__(self, directory: Path) -> None:
        self.name = "cross-encoder/ms-marco-MiniLM-L6-v2"
        self.session = _session(directory / "onnx" / "model_quint8_avx2.onnx")
        self.tokenizer = _tokenizer(directory / "tokenizer.json", 512)

    def score(self, query: str, passages: list[str], batch_size: int = 16) -> list[float]:
        scores: list[float] = []
        for start in range(0, len(passages), batch_size):
            pairs = [(query, p) for p in passages[start : start + batch_size]]
            encodings = self.tokenizer.encode_batch(pairs)
            logits = self.session.run(None, _feeds(self.session, encodings))[0]
            scores.extend(float(x) for x in logits[:, 0])
        return scores

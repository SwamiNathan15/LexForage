"""Deterministic local embedding backend for synthetic-corpus tests."""

import hashlib
import math
import re


class FakeEmbeddingModel:
    """Hash words into normalized vectors without network or model downloads."""

    def __init__(self, dimensions: int = 256) -> None:
        self.dimensions = dimensions
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dimensions
            for term in re.findall(r"[a-z0-9]+", text.casefold()):
                slot = int.from_bytes(
                    hashlib.sha256(term.encode("utf-8")).digest()[:4],
                    "big",
                ) % self.dimensions
                vector[slot] += 1.0
            magnitude = math.sqrt(sum(component * component for component in vector))
            vectors.append(
                [component / magnitude for component in vector]
                if magnitude
                else vector
            )
        return vectors

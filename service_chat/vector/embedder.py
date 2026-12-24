"""
Turns text into vectors, with a small open model that runs on this computer. Nothing is sent anywhere and nothing is paid.

BAAI/bge-small-en-v1.5 (MIT licence, 384 numbers a text, a 133 MB file): a strong retriever for its size on English text, which is what
the records are in, and it runs on one CPU. It was trained on English, so questions in other languages are found less well.

The libraries are in service_chat/requirements-vector.txt, which the images don't install by default. They're imported only when used.
"""
import hashlib
import logging
import math
import os
import re
from pathlib import Path
from typing import List, Protocol, Sequence

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str  # Kept with each vector: vectors of different models can't be compared

    def load(self) -> None: ...

    def documents(self, texts: Sequence[str]) -> List[List[float]]: ...

    def query(self, text: str) -> List[float]: ...


REPOSITORY = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
FILES = {  # Path in the repository: its SHA-256 at that revision
    "onnx/model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
}
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # What this model was trained with, for questions only
MAX_TOKENS, BATCH = 512, 8


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


class LocalEmbedder:
    name = f"{REPOSITORY}@{REVISION[:12]}"

    def __init__(self, cache_dir: str):
        self.folder = Path(cache_dir) / f"bge-small-en-v1.5-{REVISION[:12]}"
        self._session = self._tokenizer = None

    def download(self) -> None:
        """Fetch the files that are missing, and check that they are the ones we tested."""
        import httpx

        for name, expected in FILES.items():
            path = self.folder / Path(name).name
            if path.exists():
                continue
            self.folder.mkdir(parents=True, exist_ok=True)
            part = path.with_name(f"{path.name}.{os.getpid()}.part")
            logger.info("Downloading %s of %s", name, REPOSITORY)
            url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
            try:
                with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as response, part.open("wb") as file:
                    response.raise_for_status()
                    for block in response.iter_bytes(1 << 20):
                        file.write(block)
                if _sha256(part) != expected:
                    raise ValueError(f"{name} isn't the file that was expected")
                part.replace(path)
            finally:
                part.unlink(missing_ok=True)

    def load(self) -> None:
        if self._session:
            return
        import onnxruntime
        from tokenizers import Tokenizer

        self.download()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1  # One CPU, which the rest of the app shares
        options.enable_cpu_mem_arena = False  # Give memory back after a large batch
        tokenizer = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        tokenizer.enable_truncation(MAX_TOKENS)
        tokenizer.enable_padding()
        self._tokenizer = tokenizer
        self._session = onnxruntime.InferenceSession(str(self.folder / "model.onnx"), options, providers=["CPUExecutionProvider"])

    def _embed(self, texts: Sequence[str]) -> List[List[float]]:
        # Never loads here: a question must not wait for a download
        if not self._session:
            raise RuntimeError("The embedding model isn't loaded")
        import numpy

        vectors: List[List[float]] = []
        for start in range(0, len(texts), BATCH):
            encoded = self._tokenizer.encode_batch(list(texts[start:start + BATCH]))
            given = {
                "input_ids": numpy.array([e.ids for e in encoded], dtype=numpy.int64),
                "attention_mask": numpy.array([e.attention_mask for e in encoded], dtype=numpy.int64),
                "token_type_ids": numpy.array([e.type_ids for e in encoded], dtype=numpy.int64),
            }
            first = self._session.run(None, given)[0][:, 0]  # The first token stands for the whole text in this model
            vectors += (first / numpy.linalg.norm(first, axis=1, keepdims=True)).tolist()
        return vectors

    def documents(self, texts: Sequence[str]) -> List[List[float]]:
        return self._embed(texts)

    def query(self, text: str) -> List[float]:
        return self._embed([QUERY_PREFIX + text])[0]


class FakeEmbedder:
    """For tests: counts each word into one of a few places. Texts with the same words are alike. It knows nothing about meaning."""

    name = "fake"
    SIZE = 64

    def load(self) -> None:
        pass

    def query(self, text: str) -> List[float]:
        vector = [0.0] * self.SIZE
        for word in re.findall(r"\w+", text.lower()):
            vector[int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big") % self.SIZE] += 1
        length = math.sqrt(sum(value * value for value in vector))
        if not length:
            vector[0] = length = 1.0  # A cosine distance needs some length
        return [value / length for value in vector]

    def documents(self, texts: Sequence[str]) -> List[List[float]]:
        return [self.query(text) for text in texts]

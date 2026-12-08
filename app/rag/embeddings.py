"""Local TF-IDF embeddings stored in Chroma, with an optional OpenAI embedding function."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib
import numpy as np
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from chromadb.utils.embedding_functions import register_embedding_function
from sklearn.feature_extraction.text import TfidfVectorizer

from app.config import get_settings


def vectorizer_path() -> Path:
    return Path(get_settings().chroma_path) / "tfidf.joblib"


def fit_vectorizer(texts: list[str]) -> None:
    vectorizer = TfidfVectorizer(
        stop_words="english",
        ngram_range=(1, 2),
        max_features=4096,
        sublinear_tf=True,
        norm="l2",
    )
    vectorizer.fit(texts or ["empty"])
    path = vectorizer_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(vectorizer, path)


def load_vectorizer() -> TfidfVectorizer | None:
    path = vectorizer_path()
    if not path.exists():
        return None
    return joblib.load(path)


def mean_idf(text: str) -> float:
    vectorizer = load_vectorizer()
    if vectorizer is None:
        return float(len(text))
    tokens = vectorizer.build_analyzer()(text)
    vocab = vectorizer.vocabulary_
    idf = vectorizer.idf_
    scores = [float(idf[vocab[token]]) for token in tokens if token in vocab]
    if not scores:
        return 0.0
    return sum(scores) / len(scores)


@register_embedding_function
class TfidfEmbeddingFunction(EmbeddingFunction[Documents]):
    def __init__(self, vectorizer_path: str):
        self.vectorizer_path = vectorizer_path

    def __call__(self, input: Documents) -> Embeddings:
        vectorizer = joblib.load(self.vectorizer_path)
        matrix = vectorizer.transform(list(input)).toarray().astype(float)
        norms = np.linalg.norm(matrix, axis=1)
        for row, norm in enumerate(norms):
            if norm == 0:
                matrix[row, 0] = 1.0
        return [[float(value) for value in row] for row in matrix.tolist()]

    @staticmethod
    def name() -> str:
        return "incident_tfidf"

    def default_space(self) -> str:
        return "cosine"

    def get_config(self) -> dict[str, Any]:
        return {"vectorizer_path": self.vectorizer_path}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "TfidfEmbeddingFunction":
        return TfidfEmbeddingFunction(vectorizer_path=config["vectorizer_path"])


def build_embedding_function():
    settings = get_settings()
    if settings.embedding_provider == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("EMBEDDING_PROVIDER=openai requires OPENAI_API_KEY.")
        from chromadb.utils.embedding_functions import OpenAIEmbeddingFunction

        return OpenAIEmbeddingFunction(
            api_key=settings.openai_api_key,
            model_name=settings.embedding_model,
        )
    if settings.embedding_provider != "local":
        raise RuntimeError(f"Unknown EMBEDDING_PROVIDER '{settings.embedding_provider}'.")
    path = vectorizer_path()
    if not path.exists():
        raise RuntimeError("Local embedding model is missing. Rebuild the index.")
    return TfidfEmbeddingFunction(str(path))

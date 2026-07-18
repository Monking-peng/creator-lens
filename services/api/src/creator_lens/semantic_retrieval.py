import math
from typing import Any

import httpx

from creator_lens.models import VideoRecord
from creator_lens.settings import Settings


class SemanticEmbedder:
    """Create compact Qwen embeddings while keeping keyword retrieval as fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def attach_claim_embeddings(
        self,
        video: VideoRecord,
        claims: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not claims or not self.settings.llm_api_key:
            return claims
        inputs = [
            f"主题：{claim['topic']}\n视频：{video.title}\n观点：{claim['text']}"
            for claim in claims
        ]
        vectors = await self._embed(inputs)
        if vectors is None or len(vectors) != len(claims):
            return claims
        enriched: list[dict[str, Any]] = []
        for claim, vector in zip(claims, vectors, strict=True):
            item = dict(claim)
            item["embedding"] = vector
            item["embedding_model"] = self.settings.embedding_model
            enriched.append(item)
        return enriched

    async def attach_chunk_embeddings(
        self,
        video: VideoRecord,
        chunks: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not chunks or not self.settings.llm_api_key:
            return chunks
        inputs = [
            f"视频：{video.title}\n原始字幕片段：{chunk['text']}"
            for chunk in chunks
        ]
        vectors = await self._embed(inputs)
        if vectors is None or len(vectors) != len(chunks):
            return chunks
        enriched: list[dict[str, Any]] = []
        for chunk, vector in zip(chunks, vectors, strict=True):
            item = dict(chunk)
            item["embedding"] = vector
            item["embedding_model"] = self.settings.embedding_model
            enriched.append(item)
        return enriched

    async def embed_query(self, question: str) -> list[float] | None:
        if not self.settings.llm_api_key:
            return None
        vectors = await self._embed(
            [
                "Instruct: Given a question about a creator's published content, "
                "retrieve passages that directly answer it.\n"
                f"Query: {question.strip()}"
            ]
        )
        return vectors[0] if vectors else None

    async def _embed(self, inputs: list[str]) -> list[list[float]] | None:
        endpoint = f"{self.settings.llm_base_url.rstrip('/')}/embeddings"
        headers = {"Authorization": f"Bearer {self.settings.llm_api_key}"}
        vectors: list[list[float]] = []
        try:
            async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
                for offset in range(0, len(inputs), 10):
                    response = await client.post(
                        endpoint,
                        headers=headers,
                        json={
                            "model": self.settings.embedding_model,
                            "input": inputs[offset : offset + 10],
                            "dimensions": self.settings.embedding_dimensions,
                            "encoding_format": "float",
                        },
                    )
                    response.raise_for_status()
                    data = sorted(response.json()["data"], key=lambda item: item["index"])
                    vectors.extend(
                        [float(value) for value in item["embedding"]]
                        for item in data
                    )
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return None
        return vectors if len(vectors) == len(inputs) else None


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)

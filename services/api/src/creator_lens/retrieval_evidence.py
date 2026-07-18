import hashlib
from dataclasses import dataclass
from typing import Any

from creator_lens.models import VideoRecord


@dataclass
class EvidencePassage:
    id: str
    project_id: str
    video_id: str
    topic: str
    text: str
    excerpt: str
    start_seconds: float | None
    end_seconds: float | None
    confidence: float
    source_kind: str = "transcript_chunk"
    embedding: list[float] | None = None
    embedding_model: str | None = None


def build_retrieval_chunks(
    video: VideoRecord,
    target_chars: int = 320,
    maximum_chars: int = 520,
) -> list[dict[str, Any]]:
    """Group immutable transcript segments into searchable, timestamped passages."""

    chunks: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0

    def flush() -> None:
        nonlocal current, current_chars
        if not current:
            return
        text = " ".join(str(item.get("text") or "").strip() for item in current).strip()
        if text:
            first = current[0]
            last = current[-1]
            payload = f"{video.id}|{first.get('id')}|{last.get('id')}|{text}".encode()
            chunks.append(
                {
                    "id": hashlib.sha256(payload).hexdigest()[:32],
                    "text": text,
                    "excerpt": text[:720],
                    "start_seconds": first.get("start_seconds"),
                    "end_seconds": last.get("end_seconds"),
                    "embedding": None,
                    "embedding_model": None,
                }
            )
        current = []
        current_chars = 0

    for segment in video.transcript_segments or []:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        projected = current_chars + len(text)
        if current and projected > maximum_chars:
            flush()
        current.append(segment)
        current_chars += len(text)
        if current_chars >= target_chars:
            flush()
    flush()
    return chunks


def transcript_evidence_rows(
    videos: list[VideoRecord],
) -> list[tuple[EvidencePassage, VideoRecord]]:
    rows: list[tuple[EvidencePassage, VideoRecord]] = []
    for video in videos:
        chunks = video.retrieval_chunks or build_retrieval_chunks(video)
        for chunk in chunks:
            text = str(chunk.get("text") or "").strip()
            if not text:
                continue
            passage = EvidencePassage(
                id=str(chunk["id"]),
                project_id=video.project_id,
                video_id=video.id,
                topic=video.title,
                text=text,
                excerpt=str(chunk.get("excerpt") or text),
                start_seconds=chunk.get("start_seconds"),
                end_seconds=chunk.get("end_seconds"),
                confidence=0.8,
                embedding=chunk.get("embedding"),
                embedding_model=chunk.get("embedding_model"),
            )
            rows.append((passage, video))
    return rows

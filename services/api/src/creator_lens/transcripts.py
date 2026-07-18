import hashlib
import re
from pathlib import Path

TIME_RANGE = re.compile(
    r"(?P<start>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*"
    r"(?P<end>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})"
)
HTML_TAG = re.compile(r"<[^>]+>")
ASS_TAG = re.compile(r"\{[^}]+\}")
ASR_SENTENCE_END = re.compile(r"[。！？!?；;]$")


def parse_text_artifact(path: Path, video_id: str) -> tuple[str, list[dict]]:
    text = _read_text(path)
    suffix = path.suffix.lower()
    if suffix in {".srt", ".vtt"}:
        segments = _parse_timed_blocks(text, video_id)
    elif suffix in {".ass", ".ssa"}:
        segments = _parse_ass(text, video_id)
    elif suffix == ".lrc":
        segments = _parse_lrc(text, video_id)
    else:
        segments = _chunk_plain_text(text, video_id)
    joined = "\n".join(segment["text"] for segment in segments).strip()
    return joined or _clean_line(text), segments


def normalize_asr_segments(video_id: str, text: str, spans: tuple) -> list[dict]:
    if not spans:
        return _chunk_plain_text(text, video_id)
    segments: list[dict] = []
    current_text = ""
    current_start: float | None = None
    current_end: float | None = None

    for span, token in _restore_asr_punctuation(text, spans):
        if current_start is None:
            current_start = float(span.start_seconds)
        current_text = _join_asr_token(current_text, token)
        current_end = float(span.end_seconds)
        duration = current_end - current_start
        if ASR_SENTENCE_END.search(current_text) or len(current_text) >= 140 or duration >= 30:
            segments.append(
                {
                    "id": _evidence_id(video_id, current_start, current_text),
                    "start_seconds": current_start,
                    "end_seconds": current_end,
                    "text": current_text,
                }
            )
            current_text = ""
            current_start = None
            current_end = None

    if current_text and current_start is not None:
        segments.append(
            {
                "id": _evidence_id(video_id, current_start, current_text),
                "start_seconds": current_start,
                "end_seconds": current_end,
                "text": current_text,
            }
        )
    return _merge_tiny_segments(segments)


def _parse_timed_blocks(text: str, video_id: str) -> list[dict]:
    segments: list[dict] = []
    lines = text.replace("\r\n", "\n").split("\n")
    index = 0
    while index < len(lines):
        match = TIME_RANGE.search(lines[index])
        if not match:
            index += 1
            continue
        start = _timestamp_to_seconds(match.group("start"))
        end = _timestamp_to_seconds(match.group("end"))
        index += 1
        content: list[str] = []
        while index < len(lines) and lines[index].strip():
            cleaned = _clean_line(lines[index])
            if cleaned:
                content.append(cleaned)
            index += 1
        segment_text = " ".join(content).strip()
        if segment_text:
            segments.append(
                {
                    "id": _evidence_id(video_id, start, segment_text),
                    "start_seconds": start,
                    "end_seconds": end,
                    "text": segment_text,
                }
            )
        index += 1
    return _merge_tiny_segments(segments)


def _parse_ass(text: str, video_id: str) -> list[dict]:
    segments: list[dict] = []
    for line in text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        start = _ass_time_to_seconds(parts[1])
        end = _ass_time_to_seconds(parts[2])
        content = _clean_line(ASS_TAG.sub("", parts[9]).replace("\\N", " "))
        if content:
            segments.append(
                {
                    "id": _evidence_id(video_id, start, content),
                    "start_seconds": start,
                    "end_seconds": end,
                    "text": content,
                }
            )
    return _merge_tiny_segments(segments)


def _parse_lrc(text: str, video_id: str) -> list[dict]:
    pattern = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\](.*)")
    raw: list[tuple[float, str]] = []
    for line in text.splitlines():
        match = pattern.match(line.strip())
        if match:
            fraction = float(f"0.{match.group(3) or '0'}")
            start = int(match.group(1)) * 60 + int(match.group(2)) + fraction
            content = _clean_line(match.group(4))
            if content:
                raw.append((start, content))
    return [
        {
            "id": _evidence_id(video_id, start, content),
            "start_seconds": start,
            "end_seconds": raw[index + 1][0] if index + 1 < len(raw) else start + 5,
            "text": content,
        }
        for index, (start, content) in enumerate(raw)
    ]


def _chunk_plain_text(text: str, video_id: str, target_size: int = 280) -> list[dict]:
    cleaned = _clean_line(text)
    if not cleaned:
        return []
    sentences = [
        piece.strip() for piece in re.split(r"(?<=[。！？!?；;])", cleaned) if piece.strip()
    ]
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) > target_size:
            chunks.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        chunks.append(current)
    return [
        {
            "id": _evidence_id(video_id, None, chunk),
            "start_seconds": None,
            "end_seconds": None,
            "text": chunk,
        }
        for chunk in chunks
    ]


def _merge_tiny_segments(segments: list[dict], minimum_chars: int = 24) -> list[dict]:
    merged: list[dict] = []
    for segment in segments:
        if merged and len(segment["text"]) < minimum_chars:
            previous = merged[-1]
            previous["text"] = f"{previous['text']} {segment['text']}"
            previous["end_seconds"] = segment["end_seconds"]
            continue
        merged.append(segment.copy())
    return merged


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _clean_line(value: str) -> str:
    value = HTML_TAG.sub("", value)
    value = value.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", value).strip()


def _join_asr_token(current: str, token: str) -> str:
    if not current:
        return token
    if (
        current[-1].isascii()
        and current[-1].isalnum()
        and token[0].isascii()
        and token[0].isalnum()
    ):
        return f"{current} {token}"
    return f"{current}{token}"


def _restore_asr_punctuation(text: str, spans: tuple) -> list[tuple[object, str]]:
    timed_tokens = [(span, _clean_line(span.text)) for span in spans]
    timed_tokens = [(span, token) for span, token in timed_tokens if token]
    if not timed_tokens:
        return []

    transcript = _clean_line(text)
    cursor = 0
    restored: list[tuple[object, str]] = []
    for span, token in timed_tokens:
        token_start = transcript.find(token, cursor)
        if token_start < 0:
            return timed_tokens
        matched_length = len(token)
        prefix = transcript[cursor:token_start]
        if prefix and restored:
            previous_span, previous_token = restored[-1]
            restored[-1] = (previous_span, f"{previous_token}{prefix}")
        elif prefix:
            token = f"{prefix}{token}"
        restored.append((span, token))
        cursor = token_start + matched_length

    if cursor < len(transcript):
        final_span, final_token = restored[-1]
        restored[-1] = (final_span, f"{final_token}{transcript[cursor:]}")
    return restored


def _timestamp_to_seconds(value: str) -> float:
    hours, minutes, seconds = value.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _ass_time_to_seconds(value: str) -> float:
    hours, minutes, seconds = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _evidence_id(video_id: str, start: float | None, text: str) -> str:
    payload = f"{video_id}|{start}|{text}".encode()
    return hashlib.sha256(payload).hexdigest()[:24]

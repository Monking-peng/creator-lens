from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class TranscriptStrategy(StrEnum):
    PROVIDED_SUBTITLE = "provided_subtitle"
    PLATFORM_SUBTITLE = "platform_subtitle"
    LOCAL_ASR = "local_asr"


SUBTITLE_SUFFIXES = {".srt", ".vtt", ".ass", ".ssa", ".lrc"}


@dataclass(frozen=True)
class TranscriptDecision:
    strategy: TranscriptStrategy
    artifact: Path
    reason: str


def choose_transcript_strategy(
    acquired_artifact: Path,
    creator_provided_subtitle: Path | None = None,
) -> TranscriptDecision:
    if creator_provided_subtitle is not None:
        return TranscriptDecision(
            strategy=TranscriptStrategy.PROVIDED_SUBTITLE,
            artifact=creator_provided_subtitle,
            reason="Creator-provided subtitles are the highest-confidence text source.",
        )
    if acquired_artifact.suffix.lower() in SUBTITLE_SUFFIXES:
        return TranscriptDecision(
            strategy=TranscriptStrategy.PLATFORM_SUBTITLE,
            artifact=acquired_artifact,
            reason="A subtitle track was discovered, so ASR is unnecessary.",
        )
    return TranscriptDecision(
        strategy=TranscriptStrategy.LOCAL_ASR,
        artifact=acquired_artifact,
        reason="No subtitle track was available; use local Qwen3-ASR.",
    )

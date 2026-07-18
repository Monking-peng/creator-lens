from pathlib import Path
from types import SimpleNamespace

from creator_lens.pipeline import TranscriptStrategy, choose_transcript_strategy
from creator_lens.transcripts import normalize_asr_segments


def test_creator_subtitle_has_priority() -> None:
    decision = choose_transcript_strategy(Path("video.wav"), Path("creator.srt"))
    assert decision.strategy is TranscriptStrategy.PROVIDED_SUBTITLE
    assert decision.artifact == Path("creator.srt")


def test_platform_subtitle_avoids_asr() -> None:
    decision = choose_transcript_strategy(Path("BV123.zh-Hans.vtt"))
    assert decision.strategy is TranscriptStrategy.PLATFORM_SUBTITLE


def test_audio_uses_local_asr() -> None:
    decision = choose_transcript_strategy(Path("BV123.wav"))
    assert decision.strategy is TranscriptStrategy.LOCAL_ASR


def test_asr_word_timestamps_are_merged_into_evidence_sentences() -> None:
    text = "我认为真正重要的不是刷题数量，而是每次做完题之后及时分析错误原因。"
    aligned_characters = [character for character in text if character not in "，。"]
    spans = tuple(
        SimpleNamespace(
            start_seconds=index * 0.2,
            end_seconds=(index + 1) * 0.2,
            text=character,
        )
        for index, character in enumerate(aligned_characters)
    )

    segments = normalize_asr_segments("video-1", text, spans)

    assert len(segments) == 1
    assert segments[0]["text"] == text
    assert segments[0]["start_seconds"] == 0.0
    assert segments[0]["end_seconds"] == len(aligned_characters) * 0.2

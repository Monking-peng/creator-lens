import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


@dataclass(frozen=True)
class DiscoveredVideo:
    platform: str
    platform_video_id: str
    title: str
    canonical_url: str
    published_at: datetime | None
    duration_seconds: int | None
    thumbnail_url: str | None


class SourceAdapter(ABC):
    @abstractmethod
    def accepts(self, source_url: str) -> bool: ...

    @abstractmethod
    async def discover(self, source_url: str) -> list[DiscoveredVideo]: ...

    @abstractmethod
    async def acquire_text_or_audio(self, video_url: str, output_dir: Path) -> Path: ...


class BilibiliYtDlpAdapter(SourceAdapter):
    """Authorized Bilibili import backed by yt-dlp behind a replaceable boundary."""

    _hosts = ("bilibili.com", "b23.tv")

    def accepts(self, source_url: str) -> bool:
        return is_supported_bilibili_url(source_url)

    async def discover(self, source_url: str) -> list[DiscoveredVideo]:
        return await asyncio.to_thread(self._discover_sync, source_url)

    async def acquire_text_or_audio(self, video_url: str, output_dir: Path) -> Path:
        await asyncio.to_thread(output_dir.mkdir, parents=True, exist_ok=True)
        return await asyncio.to_thread(self._acquire_sync, video_url, output_dir)

    def _discover_sync(self, source_url: str) -> list[DiscoveredVideo]:
        yt_dlp = _load_yt_dlp()
        options = {
            "extract_flat": "in_playlist",
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignoreerrors": True,
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            info = downloader.extract_info(source_url, download=False)

        if not info:
            return []
        entries = info.get("entries") or [info]
        return [video for entry in entries if entry and (video := self._normalize_entry(entry))]

    def _acquire_sync(self, video_url: str, output_dir: Path) -> Path:
        import imageio_ffmpeg

        yt_dlp = _load_yt_dlp()
        output_template = str(output_dir / "%(id)s.%(ext)s")
        options: dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": output_template,
            "quiet": True,
            "no_warnings": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["zh.*", "zh-Hans", "zh-CN", "zh"],
            "subtitlesformat": "vtt/srt/best",
            "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "wav",
                    "preferredquality": "160",
                }
            ],
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            info = downloader.extract_info(video_url, download=True)
            base_path = Path(downloader.prepare_filename(info))

        subtitles = sorted(output_dir.glob(f"{base_path.stem}*.vtt")) + sorted(
            output_dir.glob(f"{base_path.stem}*.srt")
        )
        if subtitles:
            return subtitles[0]

        audio_path = base_path.with_suffix(".wav")
        if not audio_path.exists():
            raise FileNotFoundError(f"yt-dlp completed without subtitle or audio: {video_url}")
        return audio_path

    def _normalize_entry(self, entry: dict[str, Any]) -> DiscoveredVideo | None:
        video_id = str(entry.get("id") or "").strip()
        if not video_id:
            return None
        webpage_url = entry.get("webpage_url") or entry.get("url")
        if not webpage_url or not str(webpage_url).startswith("http"):
            webpage_url = f"https://www.bilibili.com/video/{video_id}"
        timestamp = entry.get("timestamp") or entry.get("release_timestamp")
        published_at = datetime.fromtimestamp(timestamp, UTC) if timestamp else None
        return DiscoveredVideo(
            platform="bilibili",
            platform_video_id=video_id,
            title=str(entry.get("title") or "未命名视频"),
            canonical_url=str(webpage_url),
            published_at=published_at,
            duration_seconds=_optional_int(entry.get("duration")),
            thumbnail_url=entry.get("thumbnail"),
        )


def choose_source_adapter(source_url: str) -> SourceAdapter:
    adapters: tuple[SourceAdapter, ...] = (BilibiliYtDlpAdapter(),)
    for adapter in adapters:
        if adapter.accepts(source_url):
            return adapter
    raise ValueError("No source adapter supports this URL yet")


def is_supported_bilibili_url(source_url: str) -> bool:
    try:
        hostname = (urlsplit(source_url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return hostname in {"bilibili.com", "b23.tv"} or hostname.endswith(
        (".bilibili.com", ".b23.tv")
    )


def _load_yt_dlp():
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError(
            "yt-dlp is not installed. Install the API runtime dependencies first."
        ) from exc
    return yt_dlp


def _optional_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None

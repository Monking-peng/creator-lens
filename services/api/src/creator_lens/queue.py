import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class CapacitySnapshot:
    active_videos: int
    active_gpu_asr_jobs: int
    max_active_videos: int
    max_gpu_asr_jobs: int


class VideoCapacityController:
    """Bounds the full pipeline separately from scarce GPU ASR capacity."""

    def __init__(self, max_active_videos: int = 5, max_gpu_asr_jobs: int = 1) -> None:
        if not 1 <= max_active_videos <= 5:
            raise ValueError("max_active_videos must be between 1 and 5")
        if max_gpu_asr_jobs != 1:
            raise ValueError("the current local runtime supports exactly one GPU ASR job")

        self._video_slots = asyncio.Semaphore(max_active_videos)
        self._gpu_slots = asyncio.Semaphore(max_gpu_asr_jobs)
        self._max_active_videos = max_active_videos
        self._max_gpu_asr_jobs = max_gpu_asr_jobs
        self._active_videos = 0
        self._active_gpu_jobs = 0
        self._counter_lock = asyncio.Lock()

    async def run_video(self, operation: Callable[[], Awaitable[T]]) -> T:
        async with self._video_slots:
            async with self._counter_lock:
                self._active_videos += 1
            try:
                return await operation()
            finally:
                async with self._counter_lock:
                    self._active_videos -= 1

    async def run_gpu_asr(self, operation: Callable[[], Awaitable[T]]) -> T:
        async with self._gpu_slots:
            async with self._counter_lock:
                self._active_gpu_jobs += 1
            try:
                return await operation()
            finally:
                async with self._counter_lock:
                    self._active_gpu_jobs -= 1

    async def snapshot(self) -> CapacitySnapshot:
        async with self._counter_lock:
            return CapacitySnapshot(
                active_videos=self._active_videos,
                active_gpu_asr_jobs=self._active_gpu_jobs,
                max_active_videos=self._max_active_videos,
                max_gpu_asr_jobs=self._max_gpu_asr_jobs,
            )

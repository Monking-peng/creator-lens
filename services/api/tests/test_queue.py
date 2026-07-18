import asyncio

import pytest

from creator_lens.queue import VideoCapacityController


@pytest.mark.asyncio
async def test_video_concurrency_never_exceeds_five() -> None:
    controller = VideoCapacityController(max_active_videos=5, max_gpu_asr_jobs=1)
    peak = 0
    peak_lock = asyncio.Lock()

    async def operation() -> None:
        nonlocal peak
        snapshot = await controller.snapshot()
        async with peak_lock:
            peak = max(peak, snapshot.active_videos)
        await asyncio.sleep(0.02)

    await asyncio.gather(*(controller.run_video(operation) for _ in range(12)))

    assert peak == 5
    assert (await controller.snapshot()).active_videos == 0


@pytest.mark.asyncio
async def test_gpu_asr_is_serialized() -> None:
    controller = VideoCapacityController(max_active_videos=5, max_gpu_asr_jobs=1)
    peak = 0

    async def gpu_operation() -> None:
        nonlocal peak
        snapshot = await controller.snapshot()
        peak = max(peak, snapshot.active_gpu_asr_jobs)
        await asyncio.sleep(0.01)

    await asyncio.gather(*(controller.run_gpu_asr(gpu_operation) for _ in range(5)))

    assert peak == 1

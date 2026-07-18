from pathlib import Path
from types import SimpleNamespace

import pytest

from creator_lens.adapters.asr import Qwen3ASRAdapter


class _OutOfMemoryModel:
    def transcribe(self, **_: object) -> list[object]:
        raise RuntimeError("CUDA out of memory")


class _WorkingModel:
    def transcribe(self, **_: object) -> list[object]:
        span = SimpleNamespace(start_time=0.0, end_time=1.25, text="测试成功")
        return [SimpleNamespace(text="测试成功", language="Chinese", time_stamps=[span])]


@pytest.mark.asyncio
async def test_inference_oom_reloads_fallback_model(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = Qwen3ASRAdapter("primary", "aligner", "fallback")
    primary = _OutOfMemoryModel()
    fallback = _WorkingModel()
    cache_releases: list[bool] = []

    monkeypatch.setattr(
        adapter,
        "_load_model",
        lambda model_name: primary if model_name == "primary" else fallback,
    )
    monkeypatch.setattr(
        "creator_lens.adapters.asr._release_cuda_memory",
        lambda: cache_releases.append(True),
    )

    result = await adapter.transcribe(Path("audio.wav"))

    assert result.model == "fallback"
    assert result.text == "测试成功"
    assert result.spans[0].end_seconds == 1.25
    assert cache_releases == [True]


@pytest.mark.asyncio
async def test_load_oom_clears_cache_before_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = Qwen3ASRAdapter("primary", "aligner", "fallback")
    fallback = _WorkingModel()
    load_attempts: list[str] = []
    cache_releases: list[bool] = []

    def load_model(model_name: str) -> object:
        load_attempts.append(model_name)
        if model_name == "primary":
            raise RuntimeError("CUDA out of memory while loading weights")
        return fallback

    monkeypatch.setattr(adapter, "_load_model", load_model)
    monkeypatch.setattr(
        "creator_lens.adapters.asr._release_cuda_memory",
        lambda: cache_releases.append(True),
    )

    model = await adapter._get_model()

    assert model is fallback
    assert adapter._loaded_model_name == "fallback"
    assert load_attempts == ["primary", "fallback"]
    assert cache_releases == [True]

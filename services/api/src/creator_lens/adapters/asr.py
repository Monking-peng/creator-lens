import asyncio
import gc
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class TranscriptSpan:
    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    language: str | None
    spans: tuple[TranscriptSpan, ...]
    model: str


class Qwen3ASRAdapter:
    """Lazy local Qwen3-ASR loader so API startup does not allocate GPU memory."""

    def __init__(self, model_name: str, aligner_name: str, fallback_model_name: str) -> None:
        self.model_name = model_name
        self.aligner_name = aligner_name
        self.fallback_model_name = fallback_model_name
        self._model: Any | None = None
        self._loaded_model_name: str | None = None
        self._load_lock = asyncio.Lock()

    async def transcribe(self, audio_path: Path, context: str = "") -> TranscriptResult:
        model = await self._get_model()
        loaded_model_name = self._loaded_model_name
        try:
            return await asyncio.to_thread(self._transcribe_sync, model, audio_path, context)
        except RuntimeError as error:
            if (
                not _looks_like_memory_error(error)
                or loaded_model_name == self.fallback_model_name
            ):
                raise
            # Drop traceback references before releasing the failed model; CUDA tensors can
            # otherwise remain reachable while the fallback model is being loaded.
            error.__traceback__ = None

        failed_model_id = id(model)
        model = None
        await self._switch_to_fallback(failed_model_id)
        fallback_model = await self._get_model()
        return await asyncio.to_thread(
            self._transcribe_sync,
            fallback_model,
            audio_path,
            context,
        )

    async def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is None:
                try:
                    self._model = await asyncio.to_thread(self._load_model, self.model_name)
                    self._loaded_model_name = self.model_name
                except RuntimeError as primary_error:
                    if not _looks_like_memory_error(primary_error):
                        raise
                    primary_error.__traceback__ = None
                    await asyncio.to_thread(_release_cuda_memory)
                    self._model = await asyncio.to_thread(
                        self._load_model,
                        self.fallback_model_name,
                    )
                    self._loaded_model_name = self.fallback_model_name
        return self._model

    async def _switch_to_fallback(self, failed_model_id: int) -> None:
        async with self._load_lock:
            if self._loaded_model_name == self.fallback_model_name:
                return
            if self._model is not None and id(self._model) != failed_model_id:
                return
            self._model = None
            self._loaded_model_name = None
            await asyncio.to_thread(_release_cuda_memory)
            self._model = await asyncio.to_thread(
                self._load_model,
                self.fallback_model_name,
            )
            self._loaded_model_name = self.fallback_model_name

    def _load_model(self, model_name: str) -> Any:
        try:
            import torch
            from qwen_asr import Qwen3ASRModel
        except ImportError as exc:
            raise RuntimeError(
                "qwen-asr is not installed. Install the optional AI dependencies first."
            ) from exc

        return Qwen3ASRModel.from_pretrained(
            model_name,
            forced_aligner=self.aligner_name,
            device_map="cuda:0",
            dtype=torch.bfloat16,
            max_inference_batch_size=1,
            max_new_tokens=1024,
            forced_aligner_kwargs={
                "dtype": torch.bfloat16,
                "device_map": "cuda:0",
            },
        )

    def _transcribe_sync(self, model: Any, audio_path: Path, context: str) -> TranscriptResult:
        results = model.transcribe(
            audio=str(audio_path),
            context=context,
            language="Chinese",
            return_time_stamps=True,
        )
        item = results[0]
        spans = tuple(
            TranscriptSpan(
                start_seconds=float(span.start_time),
                end_seconds=float(span.end_time),
                text=str(span.text).strip(),
            )
            for span in (getattr(item, "time_stamps", None) or [])
        )
        return TranscriptResult(
            text=str(item.text).strip(),
            language=getattr(item, "language", None),
            spans=spans,
            model=self._loaded_model_name or self.model_name,
        )


def _looks_like_memory_error(error: RuntimeError) -> bool:
    message = str(error).lower()
    return "out of memory" in message or "cuda" in message and "memory" in message


def _release_cuda_memory() -> None:
    gc.collect()
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

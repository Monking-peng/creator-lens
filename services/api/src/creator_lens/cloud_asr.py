import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import oss2

from creator_lens.settings import Settings


class CloudASRError(RuntimeError):
    pass


def cloud_asr_configured(settings: Settings) -> bool:
    return bool(
        settings.llm_api_key
        and settings.oss_bucket
        and settings.oss_access_key_id
        and settings.oss_access_key_secret
    )


class QwenCloudASR:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        missing = [
            name
            for name, value in (
                ("CREATOR_LENS_LLM_API_KEY", settings.llm_api_key),
                ("CREATOR_LENS_OSS_BUCKET", settings.oss_bucket),
                ("CREATOR_LENS_OSS_ACCESS_KEY_ID", settings.oss_access_key_id),
                ("CREATOR_LENS_OSS_ACCESS_KEY_SECRET", settings.oss_access_key_secret),
            )
            if not value
        ]
        if missing:
            raise CloudASRError("缺少云端配置：" + "、".join(missing))
        auth = oss2.Auth(settings.oss_access_key_id, settings.oss_access_key_secret)
        self.bucket = oss2.Bucket(auth, settings.oss_endpoint, settings.oss_bucket)

    async def upload_and_submit(
        self, project_id: str, video_id: str, audio_path: Path
    ) -> dict[str, Any]:
        object_key = f"creator-lens/{project_id}/{video_id}/{audio_path.name}"
        await asyncio.to_thread(self.bucket.put_object_from_file, object_key, str(audio_path))
        try:
            signed_url = await asyncio.to_thread(
                self.bucket.sign_url,
                "GET",
                object_key,
                self.settings.cloud_audio_url_ttl_seconds,
                slash_safe=True,
            )
            endpoint = (
                f"{self.settings.llm_base_url.split('/compatible-mode')[0].rstrip('/')}"
                "/api/v1/services/audio/asr/transcription"
            )
            body = {
                "model": self.settings.cloud_asr_model,
                "input": {"file_url": signed_url},
                "parameters": {
                    "channel_id": [0],
                    "language": "zh",
                    "enable_itn": True,
                    "enable_words": True,
                },
            }
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    endpoint,
                    headers={
                        "Authorization": f"Bearer {self.settings.llm_api_key}",
                        "Content-Type": "application/json",
                        "X-DashScope-Async": "enable",
                    },
                    json=body,
                )
            response.raise_for_status()
            payload = response.json()
            task_id = payload.get("output", {}).get("task_id")
            if not task_id:
                raise CloudASRError(f"百炼没有返回 task_id：{payload}")
            return {"task_id": task_id, "object_key": object_key, "status": "PENDING"}
        except Exception:
            await self.delete_audio(object_key)
            raise

    async def transcribe(
        self,
        project_id: str,
        video_id: str,
        audio_path: Path,
        result_path: Path,
    ) -> tuple[str, list[dict]]:
        job = await self.upload_and_submit(project_id, video_id, audio_path)
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.settings.cloud_asr_timeout_seconds
            while loop.time() < deadline:
                payload = await self.query(job["task_id"])
                output = payload.get("output", {})
                status = output.get("task_status", "UNKNOWN")
                if status == "SUCCEEDED":
                    result = await self.download_result(payload, result_path)
                    return normalize_qwen_result(video_id, result)
                if status in {"FAILED", "CANCELED"}:
                    message = output.get("message") or payload.get("message") or status
                    raise CloudASRError(f"云端转录失败：{message}")
                await asyncio.sleep(self.settings.cloud_asr_poll_interval_seconds)
            raise CloudASRError("云端转录等待超时，请稍后重试")
        finally:
            await self.delete_audio(job["object_key"])

    async def query(self, task_id: str) -> dict[str, Any]:
        base = self.settings.llm_base_url.split("/compatible-mode")[0].rstrip("/")
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.get(
                f"{base}/api/v1/tasks/{task_id}",
                headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
            )
        response.raise_for_status()
        return response.json()

    async def download_result(self, task_payload: dict[str, Any], path: Path) -> dict:
        output = task_payload.get("output", {})
        result = output.get("result") or {}
        url = result.get("transcription_url")
        if not url:
            results = output.get("results") or []
            url = results[0].get("transcription_url") if results else None
        if not url:
            raise CloudASRError(f"任务成功但没有 transcription_url：{task_payload}")
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.get(url)
        response.raise_for_status()
        payload = response.json()
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(
            path.write_text,
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return payload

    async def delete_audio(self, object_key: str) -> None:
        await asyncio.to_thread(self.bucket.delete_object, object_key)


def normalize_qwen_result(video_id: str, payload: dict[str, Any]) -> tuple[str, list[dict]]:
    transcripts = payload.get("transcripts")
    if transcripts is None:
        transcripts = payload.get("output", {}).get("transcripts", [])
    if isinstance(transcripts, dict):
        transcripts = [transcripts]
    sentences: list[dict[str, Any]] = []
    full_text_parts: list[str] = []
    for transcript in transcripts or []:
        transcript_text = str(transcript.get("text") or "").strip()
        if transcript_text:
            full_text_parts.append(transcript_text)
        for sentence in transcript.get("sentences") or []:
            text = str(sentence.get("text") or "").strip()
            if not text:
                continue
            start = _milliseconds(sentence.get("begin_time"))
            end = _milliseconds(sentence.get("end_time"))
            sentences.append(
                {
                    "id": _evidence_id(video_id, start, text),
                    "start_seconds": start,
                    "end_seconds": end,
                    "text": text,
                }
            )
    if not full_text_parts and sentences:
        full_text_parts = [sentence["text"] for sentence in sentences]
    text = "\n".join(full_text_parts).strip()
    if not text or not sentences:
        raise CloudASRError("云端结果缺少可用的转录文本或句级时间戳")
    return text, sentences


def _milliseconds(value: Any) -> float | None:
    if value is None:
        return None
    return round(float(value) / 1000, 3)


def _evidence_id(video_id: str, start: float | None, text: str) -> str:
    return hashlib.sha256(f"{video_id}|{start}|{text}".encode()).hexdigest()[:24]

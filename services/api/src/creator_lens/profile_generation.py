import asyncio
import json
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from creator_lens.domain import ProfilePayload
from creator_lens.intelligence import generate_creator_profile
from creator_lens.models import VideoRecord
from creator_lens.settings import Settings

ProfileField = Literal[
    "one_liner",
    "audience",
    "domains",
    "recurring_topics",
    "communication_style",
]


class ProfileEvidenceProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: ProfileField
    value: str = Field(min_length=1, max_length=300)
    video_id: str = Field(min_length=1, max_length=64)
    segment_id: str = Field(min_length=1, max_length=64)
    excerpt: str = Field(min_length=1, max_length=800)
    reason: str = Field(min_length=1, max_length=240)


class ProfileGenerationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: ProfilePayload
    evidence: list[ProfileEvidenceProposal] = Field(min_length=1, max_length=20)


class CreatorProfileGenerator:
    """Create a domain-neutral profile and ground every visible field in source segments."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def generate(
        self, videos: list[VideoRecord]
    ) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
        ready = [video for video in videos if video.transcript_text]
        if self.settings.llm_api_key and ready:
            try:
                raw = await self._request_profile(ready)
                generated = ProfileGenerationResponse.model_validate(
                    _normalize_profile_response(raw)
                )
                evidence = _ground_evidence(ready, generated.evidence)
                if evidence:
                    return generated.profile.model_dump(), evidence, "ai"
            except (
                httpx.HTTPError,
                KeyError,
                IndexError,
                TypeError,
                ValueError,
                ValidationError,
            ):
                pass
        profile, _ = generate_creator_profile(videos)
        return profile, _fallback_evidence(ready, profile), "rules"

    async def _request_profile(self, videos: list[VideoRecord]) -> dict[str, Any]:
        payload = {
            "samples": [
                {
                    "video_id": video.id,
                    "title": video.title,
                    "published_at": video.published_at.isoformat()
                    if video.published_at
                    else None,
                    "segments": _sample_segments(video),
                }
                for video in videos[:5]
            ]
        }
        system_prompt = (
            "你是创作者内容画像分析器。只能根据提供的视频标题和带ID的原文片段概括，"
            "不得预设创作者属于教育、数码或任何固定领域。输出严格JSON。"
            "profile必须包含one_liner、audience、domains、recurring_topics、terminology、"
            "communication_style、answer_boundaries。domains为2到6项，recurring_topics为3到10项。"
            "domains、recurring_topics、terminology、communication_style、answer_boundaries必须都是JSON数组，"
            "即使只有一项也不能输出字符串。"
            "evidence必须给出每个可见画像字段的原文依据，field只能是one_liner、audience、"
            "domains、recurring_topics、communication_style；不能为terminology或answer_boundaries生成evidence。"
            "每条evidence必须且只能包含field、value、video_id、segment_id、excerpt、reason六个字段；"
            "不能使用text代替excerpt。video_id和segment_id必须原样引用输入。"
            "不确定时降低概括范围，不得编造受众、领域或表达风格。"
        )
        request_body = {
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": "生成可人工确认的创作者画像：\n"
                    + json.dumps(payload, ensure_ascii=False),
                },
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 5000,
        }
        endpoint = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {self.settings.llm_api_key}"}
        last_error: httpx.HTTPError | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(
                    timeout=self.settings.llm_timeout_seconds
                ) as client:
                    response = await client.post(
                        endpoint,
                        headers=headers,
                        json=request_body,
                    )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return json.loads(_strip_json_fence(content))
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if attempt or exc.response.status_code not in {408, 429, 500, 502, 503, 504}:
                    raise
            except httpx.RequestError as exc:
                last_error = exc
                if attempt:
                    raise
            await asyncio.sleep(1.5)
        if last_error:
            raise last_error
        raise RuntimeError("Profile generation did not return a result")


def _sample_segments(video: VideoRecord, maximum: int = 12) -> list[dict[str, Any]]:
    segments = [segment for segment in video.transcript_segments or [] if segment.get("text")]
    if len(segments) > maximum:
        indexes = {
            round(index * (len(segments) - 1) / (maximum - 1))
            for index in range(maximum)
        }
        segments = [segments[index] for index in sorted(indexes)]
    return [
        {
            "segment_id": str(segment.get("id")),
            "start_seconds": segment.get("start_seconds"),
            "end_seconds": segment.get("end_seconds"),
            "text": str(segment.get("text"))[:700],
        }
        for segment in segments
    ]


def _ground_evidence(
    videos: list[VideoRecord],
    proposals: list[ProfileEvidenceProposal],
) -> list[dict[str, Any]]:
    video_by_id = {video.id: video for video in videos}
    segment_by_key = {
        (video.id, str(segment.get("id"))): segment
        for video in videos
        for segment in video.transcript_segments or []
    }
    grounded: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for proposal in proposals:
        video = video_by_id.get(proposal.video_id)
        segment = segment_by_key.get((proposal.video_id, proposal.segment_id))
        key = (proposal.field, proposal.video_id, proposal.segment_id)
        if video is None or segment is None or key in seen:
            continue
        seen.add(key)
        grounded.append(
            {
                "field": proposal.field,
                "value": proposal.value,
                "video_id": video.id,
                "title": video.title,
                "source_url": video.source_url,
                "segment_id": proposal.segment_id,
                "excerpt": str(segment.get("text") or "")[:720],
                "start_seconds": segment.get("start_seconds"),
                "end_seconds": segment.get("end_seconds"),
                "reason": proposal.reason,
            }
        )
    return grounded


_PROFILE_LIST_LIMITS = {
    "domains": 12,
    "recurring_topics": 20,
    "terminology": 30,
    "communication_style": 12,
    "answer_boundaries": 12,
}
_VISIBLE_PROFILE_FIELDS = {
    "one_liner",
    "audience",
    "domains",
    "recurring_topics",
    "communication_style",
}


def _normalize_profile_response(raw: Any) -> Any:
    """Repair harmless JSON shape drift before strict validation.

    Source ownership remains strict: `_ground_evidence` still replaces model
    excerpts with the exact database segment and rejects unknown IDs.
    """

    if not isinstance(raw, dict) or not isinstance(raw.get("profile"), dict):
        return raw
    profile = dict(raw["profile"])
    for field in ("one_liner", "audience"):
        value = profile.get(field)
        if isinstance(value, list):
            profile[field] = "；".join(
                str(item).strip() for item in value if str(item).strip()
            )[:300]
    for field, maximum in _PROFILE_LIST_LIMITS.items():
        value = profile.get(field)
        if isinstance(value, str):
            profile[field] = [
                item.strip()
                for item in re.split(r"[；;，,\n]+", value)
                if item.strip()
            ][:maximum]

    evidence: list[dict[str, Any]] = []
    raw_evidence = raw.get("evidence")
    if isinstance(raw_evidence, list):
        for item in raw_evidence:
            if not isinstance(item, dict):
                continue
            field = item.get("field")
            if field not in _VISIBLE_PROFILE_FIELDS:
                continue
            field_value = profile.get(field, "")
            if isinstance(field_value, list):
                field_value = "、".join(str(value) for value in field_value)
            excerpt = item.get("excerpt") or item.get("text")
            normalized = {
                "field": field,
                "value": str(item.get("value") or field_value)[:300],
                "video_id": str(item.get("video_id") or ""),
                "segment_id": str(item.get("segment_id") or ""),
                "excerpt": str(excerpt or "")[:800],
                "reason": str(item.get("reason") or "原文直接支持该画像字段")[:240],
            }
            if all(normalized[key] for key in ("value", "video_id", "segment_id", "excerpt")):
                evidence.append(normalized)
    return {"profile": profile, "evidence": evidence[:20]}


def _fallback_evidence(
    videos: list[VideoRecord], profile: dict[str, Any]
) -> list[dict[str, Any]]:
    sources = [
        (video, segment)
        for video in videos
        for segment in video.transcript_segments or []
        if str(segment.get("text") or "").strip()
    ]
    if not sources:
        return []
    fields: list[ProfileField] = [
        "one_liner",
        "audience",
        "domains",
        "recurring_topics",
        "communication_style",
    ]
    evidence: list[dict[str, Any]] = []
    for index, field in enumerate(fields):
        video, segment = sources[index % len(sources)]
        raw_value = profile.get(field, "")
        value = "、".join(raw_value) if isinstance(raw_value, list) else str(raw_value)
        evidence.append(
            {
                "field": field,
                "value": value,
                "video_id": video.id,
                "title": video.title,
                "source_url": video.source_url,
                "segment_id": str(segment.get("id")),
                "excerpt": str(segment.get("text") or "")[:720],
                "start_seconds": segment.get("start_seconds"),
                "end_seconds": segment.get("end_seconds"),
                "reason": "规则草稿使用的代表性原文",
            }
        )
    return evidence


def _strip_json_fence(value: str) -> str:
    stripped = value.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()

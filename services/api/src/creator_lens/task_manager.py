import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from creator_lens.adapters.asr import Qwen3ASRAdapter
from creator_lens.adapters.sources import choose_source_adapter
from creator_lens.cloud_asr import QwenCloudASR, cloud_asr_configured
from creator_lens.content_review import ContentReviewer
from creator_lens.intelligence import extract_claims
from creator_lens.pipeline import TranscriptStrategy, choose_transcript_strategy
from creator_lens.profile_generation import CreatorProfileGenerator
from creator_lens.queue import VideoCapacityController
from creator_lens.repository import Repository
from creator_lens.retrieval_evidence import build_retrieval_chunks
from creator_lens.semantic_retrieval import SemanticEmbedder
from creator_lens.settings import Settings
from creator_lens.transcripts import normalize_asr_segments, parse_text_artifact

logger = logging.getLogger(__name__)


class TaskManager:
    def __init__(
        self,
        repository: Repository,
        settings: Settings,
        capacity: VideoCapacityController,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self.capacity = capacity
        self.tasks: dict[str, asyncio.Task] = {}
        self.reviewer = ContentReviewer(settings)
        self.embedder = SemanticEmbedder(settings)
        self.profile_generator = CreatorProfileGenerator(settings)
        self.cloud_asr = QwenCloudASR(settings) if cloud_asr_configured(settings) else None
        self.asr = Qwen3ASRAdapter(
            model_name=settings.asr_model,
            aligner_name=settings.aligner_model,
            fallback_model_name=settings.asr_fallback_model,
        )

    def start_import(self, import_id: str) -> None:
        self._start(f"import:{import_id}", self._run_import(import_id))

    def start_remaining(self, project_id: str) -> None:
        self._start(f"remaining:{project_id}", self._run_remaining(project_id))

    def start_demo(self, project_id: str) -> None:
        self._start(f"demo:{project_id}", self._seed_demo(project_id))

    def start_video(self, video_id: str) -> None:
        self._start(
            f"video:{video_id}",
            self.capacity.run_video(lambda: self._process_video(video_id)),
        )

    def start_review(self, project_id: str) -> None:
        self._start(f"review:{project_id}", self._review_ready_videos(project_id))

    async def recover_interrupted_tasks(self) -> None:
        """Resume durable database work that was interrupted by a service restart."""

        for project in await self.repository.list_projects():
            videos = await self.repository.list_videos(project.id)
            interrupted = [video for video in videos if video.status == "processing"]
            for video in interrupted:
                await self.repository.update_video(
                    video.id,
                    status="queued",
                    progress=min(video.progress, 70),
                    error_message=None,
                )

            latest_import = await self.repository.latest_import(project.id)
            if project.status in {"discovering", "profiling"} and latest_import:
                await self.repository.update_import(
                    latest_import.id,
                    status="queued",
                    message="服务重启后正在恢复代表性样本处理",
                )
                self.start_import(latest_import.id)
            elif project.status == "processing":
                self.start_remaining(project.id)
            elif interrupted and project.status in {"ready", "ready_with_errors"}:
                for video in interrupted:
                    self.start_video(video.id)

    def is_running(self, key: str) -> bool:
        task = self.tasks.get(key)
        return bool(task and not task.done())

    async def cancel_project(self, project_id: str) -> None:
        latest_import = await self.repository.latest_import(project_id)
        videos = await self.repository.list_videos(project_id)
        keys = {f"remaining:{project_id}", f"review:{project_id}", f"demo:{project_id}"}
        if latest_import:
            keys.add(f"import:{latest_import.id}")
        keys.update(f"video:{video.id}" for video in videos)
        active = [
            task
            for key in keys
            if (task := self.tasks.get(key)) is not None and not task.done()
        ]
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)

        for video in await self.repository.list_videos(project_id):
            if video.status in {"queued", "processing"}:
                await self.repository.update_video(
                    video.id,
                    status="cancelled",
                    error_message=None,
                )
        if latest_import and latest_import.status not in {"completed", "completed_with_errors"}:
            await self.repository.update_import(
                latest_import.id,
                status="cancelled",
                message="处理已由用户停止",
            )
        await self.repository.update_project(
            project_id,
            status="cancelled",
            current_step="处理已停止，可稍后继续",
        )

    async def resume_project(self, project_id: str) -> None:
        for video in await self.repository.list_videos(project_id):
            if video.status == "cancelled":
                await self.repository.update_video(
                    video.id,
                    status="queued",
                    error_message=None,
                )
        self.start_remaining(project_id)

    async def shutdown(self) -> None:
        active = [task for task in self.tasks.values() if not task.done()]
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)

    def _start(self, key: str, coroutine) -> None:
        existing = self.tasks.get(key)
        if existing and not existing.done():
            return
        task = asyncio.create_task(coroutine, name=key)
        self.tasks[key] = task
        task.add_done_callback(lambda completed: self._task_finished(key, completed))

    def _task_finished(self, key: str, task: asyncio.Task) -> None:
        self.tasks.pop(key, None)
        if not task.cancelled():
            task.exception()

    async def _run_import(self, import_id: str) -> None:
        import_run = await self.repository.get_import(import_id)
        if import_run is None:
            return
        try:
            await self.repository.update_import(
                import_id,
                status="discovering",
                stage="discover",
                message="正在读取视频目录",
            )
            await self.repository.update_project(
                import_run.project_id,
                status="discovering",
                current_step="读取视频目录",
            )
            videos = await self.repository.list_videos(import_run.project_id)
            imported = [video for video in videos if video.import_id == import_id]
            if import_run.mode == "platform_url":
                adapter = choose_source_adapter(import_run.source_url or "")
                discovered = await adapter.discover(import_run.source_url or "")
                if not discovered:
                    raise RuntimeError("没有读取到公开视频，请检查链接或改用文件上传")
                imported = []
                for item in discovered:
                    video = await self.repository.add_video(
                        project_id=import_run.project_id,
                        import_id=import_id,
                        platform=item.platform,
                        platform_video_id=item.platform_video_id,
                        title=item.title,
                        source_url=item.canonical_url,
                        published_at=item.published_at,
                        duration_seconds=item.duration_seconds,
                        thumbnail_url=item.thumbnail_url,
                    )
                    imported.append(video)
            await self.repository.update_import(
                import_id,
                status="processing_sample",
                stage="acquire",
                message="正在处理代表性样本",
                total_videos=len(imported),
            )
            if not imported:
                raise RuntimeError("没有可以处理的文件")

            sample_ids = _select_sample_ids(imported, maximum=3)
            for video in imported:
                await self.repository.update_video(
                    video.id, is_profile_sample=video.id in sample_ids
                )

            await self.repository.update_project(
                import_run.project_id,
                status="profiling",
                current_step=f"处理 {len(sample_ids)} 个代表性样本",
            )
            await asyncio.gather(
                *(
                    self.capacity.run_video(lambda video_id=video_id: self._process_video(video_id))
                    for video_id in sample_ids
                )
            )
            await self._refresh_import_progress(import_id)
            all_videos = await self.repository.list_videos(import_run.project_id)
            profile, evidence, generated_by = await self.profile_generator.generate(
                [video for video in all_videos if video.id in sample_ids]
            )
            await self.repository.save_profile(
                import_run.project_id,
                profile,
                evidence,
                status="draft",
                generated_by=generated_by,
            )
            await self.repository.update_project(
                import_run.project_id,
                status="awaiting_profile_confirmation",
                current_step="等待确认 Creator Profile",
            )
            await self.repository.update_import(
                import_id,
                status="awaiting_profile_confirmation",
                stage="extract",
                message="代表性样本已处理，请确认Creator Profile",
            )
        except Exception as exc:
            await self.repository.update_import(
                import_id,
                status="failed",
                message=_actionable_error(exc),
            )
            await self.repository.update_project(
                import_run.project_id,
                status="failed",
                current_step="导入失败，可修改链接或上传文件重试",
            )

    async def _run_remaining(self, project_id: str) -> None:
        latest_import = await self.repository.latest_import(project_id)
        try:
            await self.repository.update_project(
                project_id,
                status="processing",
                current_step="处理完整视频档案",
            )
            if latest_import:
                await self.repository.update_import(
                    latest_import.id,
                    status="processing_all",
                    stage="transcribe",
                    message="Creator Profile已确认，正在处理全部内容",
                )
            videos = await self.repository.list_videos(project_id)
            project = await self.repository.get_project(project_id)
            if project and project.profile_data:
                for video in videos:
                    if video.status == "ready":
                        await self._replace_reviewed_claims(video, project.profile_data)

            await asyncio.gather(
                *(
                    self._resume_or_process_video(video)
                    for video in videos
                    if video.status not in {"ready", "cloud_pending"}
                )
            )
            refreshed = await self.repository.list_videos(project_id)
            ready = sum(video.status == "ready" for video in refreshed)
            failed = sum(video.status == "failed" for video in refreshed)
            cloud_pending = sum(video.status == "cloud_pending" for video in refreshed)
            unfinished = sum(
                video.status not in {"ready", "failed", "cloud_pending"}
                for video in refreshed
            )

            if latest_import:
                await self._refresh_import_progress(latest_import.id)

            if unfinished:
                return
            if ready == 0 and failed and not cloud_pending:
                project_status = "failed"
                import_status = "failed"
                project_step = "全部视频处理失败，请检查素材后重试"
                import_message = project_step
            elif failed or cloud_pending:
                project_status = "ready_with_errors"
                import_status = "completed_with_errors"
                details = []
                if failed:
                    details.append(f"{failed}条失败")
                if cloud_pending:
                    details.append(f"{cloud_pending}条待云端处理")
                summary = "、".join(details)
                project_step = f"档案部分可用，{summary}"
                import_message = f"已完成可用内容，{summary}"
            else:
                project_status = "ready"
                import_status = "completed"
                project_step = "档案可用"
                import_message = "完整档案已处理，可以开始检索与提问"

            if latest_import:
                await self.repository.update_import(
                    latest_import.id,
                    status=import_status,
                    stage="ready",
                    message=import_message,
                )
            await self.repository.update_project(
                project_id,
                status=project_status,
                current_step=project_step,
            )
        except Exception as exc:
            message = _actionable_error(exc)
            if latest_import:
                await self.repository.update_import(
                    latest_import.id,
                    status="failed",
                    message=message,
                )
            await self.repository.update_project(
                project_id,
                status="failed",
                current_step=message,
            )

    async def _resume_or_process_video(self, video) -> None:
        existing = self.tasks.get(f"video:{video.id}")
        if existing and existing is not asyncio.current_task() and not existing.done():
            await existing
            return
        await self.capacity.run_video(lambda: self._process_video(video.id))

    async def _process_video(self, video_id: str) -> None:
        video = await self.repository.get_video(video_id)
        if video is None or video.status in {"ready", "cloud_pending"}:
            return
        try:
            await self.repository.update_video(
                video_id,
                status="processing",
                stage="acquire",
                progress=12,
                error_message=None,
            )
            artifact = Path(video.local_path) if video.local_path else None
            if artifact is None or not artifact.exists():
                if not video.source_url:
                    raise RuntimeError("缺少可以处理的文件或来源链接")
                adapter = choose_source_adapter(video.source_url)
                output_dir = Path(self.settings.data_dir) / "imports" / video.project_id / video.id
                artifact = _find_existing_artifact(output_dir)
                if artifact is None:
                    artifact = await adapter.acquire_text_or_audio(video.source_url, output_dir)
                await self.repository.update_video(
                    video_id,
                    local_path=str(artifact.resolve()),
                )

            await self.repository.update_video(video_id, stage="transcribe", progress=42)
            decision = choose_transcript_strategy(artifact)
            if decision.strategy in {
                TranscriptStrategy.PROVIDED_SUBTITLE,
                TranscriptStrategy.PLATFORM_SUBTITLE,
            } or artifact.suffix.lower() in {".txt", ".md"}:
                transcript, segments = await asyncio.to_thread(
                    parse_text_artifact, artifact, video_id
                )
                transcript_source = decision.strategy.value
            elif self.cloud_asr is not None:
                result_path = (
                    Path(self.settings.data_dir)
                    / "cloud-asr"
                    / video.project_id
                    / video.id
                    / "transcription.json"
                )
                transcript, segments = await self.cloud_asr.transcribe(
                    video.project_id,
                    video.id,
                    artifact,
                    result_path,
                )
                transcript_source = f"cloud_asr:{self.settings.cloud_asr_model}"
            else:
                result = await self.capacity.run_gpu_asr(
                    lambda: self.asr.transcribe(artifact, context="")
                )
                transcript = result.text
                segments = normalize_asr_segments(video_id, result.text, result.spans)
                transcript_source = f"local_asr:{result.model}"

            if not transcript.strip():
                raise RuntimeError("字幕或语音识别结果为空")
            await self.repository.update_video(
                video_id,
                stage="extract",
                progress=76,
                transcript_source=transcript_source,
                transcript_text=transcript,
                transcript_segments=segments,
            )
            refreshed = await self.repository.get_video(video_id)
            project = await self.repository.get_project(video.project_id)
            if refreshed is None:
                raise RuntimeError("视频记录在处理过程中丢失")
            await self._replace_reviewed_claims(
                refreshed, project.profile_data if project else None
            )
            await self.repository.update_video(
                video_id,
                status="ready",
                stage="ready",
                progress=100,
            )
        except Exception as exc:
            await self.repository.update_video(
                video_id,
                status="failed",
                progress=100,
                error_message=_actionable_error(exc),
            )

    async def _replace_reviewed_claims(self, video, profile: dict[str, Any] | None) -> int:
        candidates = extract_claims(video, profile)
        claims = await self.reviewer.review_claims(video, candidates, profile)
        claims = await self.embedder.attach_claim_embeddings(video, claims)
        chunks = build_retrieval_chunks(video)
        chunks = await self.embedder.attach_chunk_embeddings(video, chunks)
        await self.repository.update_video(video.id, retrieval_chunks=chunks)
        await self.repository.replace_claims(video.id, claims)
        return len(claims)

    async def _review_ready_videos(self, project_id: str) -> None:
        project = await self.repository.get_project(project_id)
        if project is None:
            return
        videos = await self.repository.list_videos(project_id)
        for video in videos:
            if video.status == "ready" and video.transcript_segments:
                await self._replace_reviewed_claims(video, project.profile_data)

    async def _refresh_import_progress(self, import_id: str) -> None:
        import_run = await self.repository.get_import(import_id)
        if import_run is None:
            return
        videos = await self.repository.list_videos(import_run.project_id)
        related = [video for video in videos if video.import_id == import_id]
        await self.repository.update_import(
            import_id,
            total_videos=len(related),
            processed_videos=sum(video.status == "ready" for video in related),
            failed_videos=sum(video.status == "failed" for video in related),
        )

    async def _seed_demo(self, project_id: str) -> None:
        await self.repository.update_project(
            project_id,
            status="processing",
            current_step="载入示例知识档案",
        )
        import_run = await self.repository.create_import(
            project_id,
            mode="demo",
            source_url=None,
            authorization_confirmed=True,
        )
        profile = {
            "one_liner": "一位面向高中生讨论认知、选择与学习方法的内容创作者。",
            "audience": "正在备考，同时希望改善判断方式和长期规划的高中生",
            "domains": ["认知方法", "学习策略", "选择与规划"],
            "recurring_topics": ["信息差", "学习效率", "志愿选择", "长期主义", "情绪管理"],
            "terminology": ["认知框架", "有效努力", "机会成本", "信息密度", "长期反馈"],
            "communication_style": ["结构化分点", "偏好举例说明", "会说明条件与边界"],
            "answer_boundaries": [
                "只总结档案中有证据支持的观点",
                "不冒充博主本人回答",
                "涉及个体选择时保留条件差异",
            ],
        }
        seeded: list[Any] = []
        base_date = datetime.now(UTC) - timedelta(days=150)
        for index, item in enumerate(_demo_videos()):
            video = await self.repository.add_video(
                project_id=project_id,
                import_id=import_run.id,
                platform="bilibili",
                platform_video_id=f"DEMO{index + 1}",
                title=item["title"],
                source_url=f"https://www.bilibili.com/video/DEMO{index + 1}",
                published_at=base_date + timedelta(days=index * 28),
                duration_seconds=item["duration"],
                status="ready",
                stage="ready",
                progress=100,
                transcript_source="demo_subtitle",
                transcript_text=" ".join(segment["text"] for segment in item["segments"]),
                transcript_segments=item["segments"],
                is_profile_sample=index < 3,
            )
            seeded.append(video)
            await self._replace_reviewed_claims(video, profile)
        await self.repository.save_profile(
            project_id,
            profile,
            [],
            status="confirmed",
            generated_by="demo",
        )
        await self.repository.update_import(
            import_run.id,
            status="completed",
            stage="ready",
            message="示例档案已载入",
            total_videos=len(seeded),
            processed_videos=len(seeded),
        )
        await self.repository.update_project(
            project_id,
            status="ready",
            current_step="示例档案可用",
        )


def _select_sample_ids(videos: list, maximum: int) -> set[str]:
    if len(videos) <= maximum:
        return {video.id for video in videos}
    ordered = sorted(videos, key=lambda video: video.published_at or video.created_at)
    positions = {0, len(ordered) // 2, len(ordered) - 1}
    return {ordered[position].id for position in sorted(positions)[:maximum]}


def _find_existing_artifact(output_dir: Path) -> Path | None:
    for pattern in ("*.vtt", "*.srt", "*.txt", "*.md", "*.wav", "*.m4a", "*.mp3"):
        if matches := sorted(output_dir.glob(pattern)):
            return matches[0]
    return None


def _actionable_error(error: Exception) -> str:
    message = re.sub(r"\s+", " ", str(error)).strip()
    lowered = message.lower()
    logger.error(
        "CreatorLens background task failed: %s",
        type(error).__name__,
        exc_info=(type(error), error, error.__traceback__),
    )
    if "ffmpeg" in lowered:
        return "缺少音频处理组件。请重新运行项目准备脚本后重试。"
    if "qwen-asr" in lowered:
        return "本地Qwen3-ASR尚未安装。可以先上传字幕文件，或运行AI模型安装步骤。"
    if "out of memory" in lowered or "cuda" in lowered and "memory" in lowered:
        return "显存不足。系统将尝试0.6B模型；如仍失败，请关闭占用GPU的软件后重试。"
    if "云端转录等待超时" in message:
        return "云端转录等待超时。任务可以稍后继续或重新提交。"
    if "云端转录失败" in message or "http" in lowered:
        return "云端服务暂时没有完成处理，请稍后重试。"
    safe_prefixes = (
        "没有读取到公开视频",
        "没有可以处理的文件",
        "缺少可以处理的文件或来源链接",
        "字幕或语音识别结果为空",
        "本地Qwen3-ASR尚未安装",
    )
    if message.startswith(safe_prefixes):
        return message[:220]
    return "处理失败，详细原因已记录。请重试或更换素材。"


def _demo_videos() -> list[dict[str, Any]]:
    contents = [
        (
            "高三最容易被忽略的不是努力，而是信息差",
            [
                "很多同学把所有问题都归结成不够努力，但真正拉开差距的，往往是你不知道应该把力气用在哪里。",
                "信息差不是知道一个秘密，而是更早理解规则、路径和选择的后果。",
                "建议每周留出固定时间整理信息来源，不要一边焦虑一边被动刷碎片信息。",
            ],
        ),
        (
            "学习时间很长，为什么成绩没有明显变化",
            [
                "学习时长不是最重要的指标，有效反馈次数才更接近真实进步。",
                "如果做完题只看答案对错，却不知道自己为什么错，那么重复十次也可能在重复同一个漏洞。",
                "更好的做法是记录错误类型，并且在两三天后重新测试，而不是当天觉得听懂了就结束。",
            ],
        ),
        (
            "选专业时，兴趣和现实到底怎么平衡",
            [
                "兴趣不是一个静态标签，它会随着能力、环境和正反馈变化。",
                "选择专业时不要只问喜不喜欢，还要问这个领域的日常工作是什么，以及自己是否愿意长期承受它的训练方式。",
                "我更建议先排除明显不能接受的选项，再在剩余范围里比较机会成本。",
            ],
        ),
        (
            "焦虑的时候，不要急着制定更满的计划",
            [
                "焦虑常常会让人用制定计划代替真正行动，计划越满，失败后的自我否定越强。",
                "关键是先找到今天最小但可验证的一步，让身体重新获得完成反馈。",
                "情绪管理不是把焦虑消灭，而是避免让焦虑接管下一次具体选择。",
            ],
        ),
        (
            "长期主义不是一直坚持同一件事",
            [
                "长期主义不是机械坚持，它的核心是在长期目标不变时持续修正方法。",
                "如果外部条件和反馈已经变化，继续重复旧路径不叫坚持，而是在逃避重新判断。",
                "真正值得保留的是复盘能力，以及对长期反馈的耐心。",
            ],
        ),
    ]
    videos = []
    for video_index, (title, sentences) in enumerate(contents):
        segments = []
        for sentence_index, sentence in enumerate(sentences):
            start = sentence_index * 42 + 18
            segments.append(
                {
                    "id": f"demo-{video_index + 1}-{sentence_index + 1}",
                    "start_seconds": float(start),
                    "end_seconds": float(start + 28),
                    "text": sentence,
                }
            )
        videos.append({"title": title, "duration": 420 + video_index * 75, "segments": segments})
    return videos

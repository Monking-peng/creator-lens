from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from creator_lens.models import (
    AnswerRecord,
    ClaimRecord,
    ImportRecord,
    ProjectRecord,
    VideoRecord,
)


class Repository:
    def __init__(self, sessions: async_sessionmaker) -> None:
        self.sessions = sessions

    async def create_project(self, display_name: str) -> ProjectRecord:
        async with self.sessions() as session:
            project = ProjectRecord(display_name=display_name)
            session.add(project)
            await session.commit()
            await session.refresh(project)
            return project

    async def list_projects(self) -> list[ProjectRecord]:
        async with self.sessions() as session:
            result = await session.scalars(
                select(ProjectRecord).order_by(desc(ProjectRecord.updated_at))
            )
            return list(result)

    async def get_project(self, project_id: str) -> ProjectRecord | None:
        async with self.sessions() as session:
            return await session.get(ProjectRecord, project_id)

    async def delete_project(self, project_id: str) -> None:
        async with self.sessions() as session:
            project = await session.get(ProjectRecord, project_id)
            if project is None:
                return
            await session.delete(project)
            await session.commit()

    async def update_project(self, project_id: str, **values: Any) -> ProjectRecord:
        async with self.sessions() as session:
            project = await session.get(ProjectRecord, project_id)
            if project is None:
                raise KeyError(project_id)
            for key, value in values.items():
                setattr(project, key, value)
            await session.commit()
            await session.refresh(project)
            return project

    async def create_import(
        self,
        project_id: str,
        mode: str,
        source_url: str | None,
        authorization_confirmed: bool,
    ) -> ImportRecord:
        async with self.sessions() as session:
            import_run = ImportRecord(
                project_id=project_id,
                mode=mode,
                source_url=source_url,
                authorization_confirmed=authorization_confirmed,
            )
            session.add(import_run)
            await session.commit()
            await session.refresh(import_run)
            return import_run

    async def get_import(self, import_id: str) -> ImportRecord | None:
        async with self.sessions() as session:
            return await session.get(ImportRecord, import_id)

    async def delete_import(self, import_id: str) -> None:
        async with self.sessions() as session:
            import_run = await session.get(ImportRecord, import_id)
            if import_run is not None:
                await session.delete(import_run)
                await session.commit()

    async def latest_import(self, project_id: str) -> ImportRecord | None:
        async with self.sessions() as session:
            return await session.scalar(
                select(ImportRecord)
                .where(ImportRecord.project_id == project_id)
                .order_by(desc(ImportRecord.created_at))
                .limit(1)
            )

    async def update_import(self, import_id: str, **values: Any) -> ImportRecord:
        async with self.sessions() as session:
            import_run = await session.get(ImportRecord, import_id)
            if import_run is None:
                raise KeyError(import_id)
            for key, value in values.items():
                setattr(import_run, key, value)
            await session.commit()
            await session.refresh(import_run)
            return import_run

    async def add_video(self, **values: Any) -> VideoRecord:
        async with self.sessions() as session:
            existing = await session.scalar(
                select(VideoRecord).where(
                    VideoRecord.project_id == values["project_id"],
                    VideoRecord.platform == values["platform"],
                    VideoRecord.platform_video_id == values["platform_video_id"],
                )
            )
            if existing is not None:
                if values.get("import_id"):
                    existing.import_id = values["import_id"]
                await session.commit()
                await session.refresh(existing)
                return existing
            video = VideoRecord(**values)
            session.add(video)
            await session.commit()
            await session.refresh(video)
            return video

    async def get_video(self, video_id: str) -> VideoRecord | None:
        async with self.sessions() as session:
            return await session.get(VideoRecord, video_id)

    async def list_videos(self, project_id: str) -> list[VideoRecord]:
        async with self.sessions() as session:
            result = await session.scalars(
                select(VideoRecord)
                .where(VideoRecord.project_id == project_id)
                .order_by(desc(VideoRecord.published_at), VideoRecord.created_at)
            )
            return list(result)

    async def update_video(self, video_id: str, **values: Any) -> VideoRecord:
        async with self.sessions() as session:
            video = await session.get(VideoRecord, video_id)
            if video is None:
                raise KeyError(video_id)
            for key, value in values.items():
                setattr(video, key, value)
            await session.commit()
            await session.refresh(video)
            return video

    async def video_counts(self, project_id: str) -> dict[str, int]:
        async with self.sessions() as session:
            rows = await session.execute(
                select(VideoRecord.status, func.count(VideoRecord.id))
                .where(VideoRecord.project_id == project_id)
                .group_by(VideoRecord.status)
            )
            counts = {status: count for status, count in rows}
            counts["total"] = sum(counts.values())
            return counts

    async def replace_claims(self, video_id: str, claims: Iterable[dict[str, Any]]) -> None:
        async with self.sessions() as session:
            await session.execute(delete(ClaimRecord).where(ClaimRecord.video_id == video_id))
            session.add_all([ClaimRecord(video_id=video_id, **claim) for claim in claims])
            await session.commit()

    async def list_claim_rows(self, project_id: str) -> list[tuple[ClaimRecord, VideoRecord]]:
        async with self.sessions() as session:
            rows = await session.execute(
                select(ClaimRecord, VideoRecord)
                .join(VideoRecord, VideoRecord.id == ClaimRecord.video_id)
                .where(ClaimRecord.project_id == project_id)
                .order_by(desc(VideoRecord.published_at), ClaimRecord.created_at)
            )
            return list(rows.tuples())

    async def save_profile(
        self,
        project_id: str,
        profile_data: dict[str, Any],
        evidence: list[dict[str, Any]],
        status: str,
        generated_by: str | None = None,
    ) -> ProjectRecord:
        values: dict[str, Any] = {
            "profile_data": profile_data,
            "profile_evidence": evidence,
            "profile_status": status,
        }
        if generated_by is not None:
            values["profile_generated_by"] = generated_by
        return await self.update_project(project_id, **values)

    async def save_answer(
        self,
        project_id: str,
        question: str,
        answer: str,
        evidence: list[dict[str, Any]],
        confidence: float,
        retrieval_trace: list[dict[str, Any]],
    ) -> AnswerRecord:
        async with self.sessions() as session:
            record = AnswerRecord(
                project_id=project_id,
                question=question,
                answer=answer,
                evidence=evidence,
                confidence=confidence,
                retrieval_trace=retrieval_trace,
            )
            session.add(record)
            await session.commit()
            await session.refresh(record)
            return record

    async def list_answers(self, project_id: str, limit: int = 100) -> list[AnswerRecord]:
        async with self.sessions() as session:
            result = await session.scalars(
                select(AnswerRecord)
                .where(AnswerRecord.project_id == project_id)
                .order_by(desc(AnswerRecord.created_at))
                .limit(limit)
            )
            return list(result)

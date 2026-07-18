import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
API_SRC = PROJECT_ROOT / "services" / "api" / "src"
sys.path.insert(0, str(API_SRC))

from creator_lens.cloud_asr import (  # noqa: E402
    CloudASRError,
    QwenCloudASR,
    normalize_qwen_result,
)
from creator_lens.settings import Settings  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upload pending CreatorLens audio to Qwen ASR")
    parser.add_argument("--action", choices=("submit", "poll", "run"), default="run")
    parser.add_argument("--project-id", required=True)
    return parser.parse_args()


def database() -> sqlite3.Connection:
    connection = sqlite3.connect(PROJECT_ROOT / "services" / "api" / "data" / "creator_lens.db")
    connection.row_factory = sqlite3.Row
    return connection


def state_path(project_id: str) -> Path:
    return PROJECT_ROOT / "data" / "cloud-handoff" / project_id / "jobs.json"


def load_state(project_id: str) -> dict:
    path = state_path(project_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"jobs": {}}


def save_state(project_id: str, state: dict) -> None:
    path = state_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def find_audio(project_id: str, video_id: str) -> Path:
    directory = PROJECT_ROOT / "data" / "cloud-handoff" / project_id / video_id
    matches = [path for path in directory.glob("audio.*") if path.suffix != ".part"]
    if len(matches) != 1:
        raise CloudASRError(f"{video_id} 没有唯一的待上传音轨")
    return matches[0]


async def submit(project_id: str, cloud: QwenCloudASR, state: dict) -> None:
    db = database()
    rows = db.execute(
        "select id,title from videos "
        "where project_id=? and status='cloud_pending' order by created_at",
        (project_id,),
    ).fetchall()
    for row in rows:
        if state["jobs"].get(row["id"], {}).get("task_id"):
            continue
        audio = find_audio(project_id, row["id"])
        print(f"上传：{row['title']} ({audio.stat().st_size / 1024 / 1024:.2f} MB)")
        job = await cloud.upload_and_submit(project_id, row["id"], audio)
        state["jobs"][row["id"]] = {
            **job,
            "title": row["title"],
            "audio_path": str(audio),
        }
        save_state(project_id, state)
        print(f"已提交：{job['task_id']}")
    db.close()


async def poll(project_id: str, cloud: QwenCloudASR, state: dict, wait: bool) -> None:
    while True:
        unfinished = 0
        for video_id, job in state["jobs"].items():
            if job.get("status") in {"SUCCEEDED", "FAILED"}:
                continue
            payload = await cloud.query(job["task_id"])
            status = payload.get("output", {}).get("task_status", "UNKNOWN")
            job["status"] = status
            print(f"{job['title']}：{status}")
            if status == "SUCCEEDED":
                result_path = state_path(project_id).parent / video_id / "transcription.json"
                result = await cloud.download_result(payload, result_path)
                text, segments = normalize_qwen_result(video_id, result)
                db = database()
                db.execute(
                    "update videos set status='ready',stage='ready',progress=100,"
                    "transcript_source=?,transcript_text=?,transcript_segments=?,"
                    "error_message=null,local_path=? where id=?",
                    (
                        "cloud_asr:qwen3-asr-flash-filetrans",
                        text,
                        json.dumps(segments, ensure_ascii=False),
                        job["audio_path"],
                        video_id,
                    ),
                )
                db.commit()
                db.close()
                await cloud.delete_audio(job["object_key"])
                job["result_path"] = str(result_path)
                job["remote_audio_deleted"] = True
            elif status in {"FAILED", "CANCELED", "UNKNOWN"}:
                if status == "UNKNOWN":
                    unfinished += 1
                else:
                    job["error"] = payload.get("output", {}).get("message") or str(payload)
            else:
                unfinished += 1
            save_state(project_id, state)
        if not wait or unfinished == 0:
            break
        await asyncio.sleep(8)


async def main() -> None:
    args = parse_args()
    settings = Settings()
    cloud = QwenCloudASR(settings)
    state = load_state(args.project_id)
    if args.action in {"submit", "run"}:
        await submit(args.project_id, cloud, state)
    if args.action in {"poll", "run"}:
        await poll(args.project_id, cloud, state, wait=args.action == "run")


if __name__ == "__main__":
    asyncio.run(main())

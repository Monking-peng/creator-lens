import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { ProcessingView } from "@/components/views/processing-view";
import type { Project, VideoItem } from "@/lib/types";

const baseProject: Project = {
  id: "project-1",
  display_name: "测试档案",
  status: "ready_with_errors",
  current_step: "档案部分可用",
  profile_status: "confirmed",
  total_videos: 2,
  ready_videos: 1,
  failed_videos: 1,
  created_at: "2025-01-01T00:00:00Z",
  updated_at: "2025-01-01T00:00:00Z",
};

const videos: VideoItem[] = [
  {
    id: "ready-video",
    platform: "upload",
    title: "完成视频",
    source_url: null,
    thumbnail_url: null,
    published_at: null,
    duration_seconds: null,
    status: "ready",
    stage: "ready",
    progress: 100,
    transcript_source: "provided_subtitle",
    transcript_preview: "完成",
    error_message: null,
    is_profile_sample: true,
  },
  {
    id: "failed-video",
    platform: "upload",
    title: "失败视频",
    source_url: null,
    thumbnail_url: null,
    published_at: null,
    duration_seconds: null,
    status: "failed",
    stage: "transcribe",
    progress: 100,
    transcript_source: null,
    transcript_preview: null,
    error_message: "识别失败",
    is_profile_sample: false,
  },
];

const callbacks = {
  onRefresh: vi.fn(),
  onOpenProfile: vi.fn(),
  onOpenAsk: vi.fn(),
  onCancelProcessing: vi.fn(),
  onResumeProcessing: vi.fn(),
};

test("reports partial completion instead of claiming all videos succeeded", () => {
  render(<ProcessingView project={baseProject} videos={videos} {...callbacks} />);

  expect(screen.getByText("档案已经可以使用，但仍有素材未完成")).toBeTruthy();
  expect(screen.queryByText("全部内容已整理完成。")).toBeNull();
});

test("offers a clear resume action after cancellation", async () => {
  const user = userEvent.setup();
  const onResumeProcessing = vi.fn();
  render(
    <ProcessingView
      project={{ ...baseProject, status: "cancelled" }}
      videos={videos}
      {...callbacks}
      onResumeProcessing={onResumeProcessing}
    />,
  );

  await user.click(screen.getByRole("button", { name: /继续处理/ }));
  expect(onResumeProcessing).toHaveBeenCalledOnce();
});

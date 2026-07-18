import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { EvidenceDrawer } from "@/components/evidence-drawer";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  API_BASE_URL: "http://localhost:8020",
  api: { getTranscript: vi.fn() },
}));

const getTranscript = vi.mocked(api.getTranscript);

beforeEach(() => {
  getTranscript.mockResolvedValue({
    video_id: "video-1",
    video_title: "学习方法",
    source_url: "https://www.bilibili.com/video/BV1TEST",
    source_available: true,
    transcript_source: "provided_subtitle",
    segments: Array.from({ length: 9 }, (_, index) => ({
      id: `segment-${index}`,
      start_seconds: index * 10,
      end_seconds: index * 10 + 8,
      text: index === 4 ? "真正重要的是有效反馈。" : `上下文片段 ${index}`,
    })),
  });
});

test("shows surrounding transcript and can expand to the full source", async () => {
  const user = userEvent.setup();
  render(
    <EvidenceDrawer
      videoId="video-1"
      videoTitle="学习方法"
      sourceUrl="https://www.bilibili.com/video/BV1TEST"
      startSeconds={42}
      onClose={() => undefined}
    />,
  );

  expect(await screen.findByText("真正重要的是有效反馈。")).toBeTruthy();
  expect(screen.queryByText("上下文片段 0")).toBeNull();

  await user.click(screen.getByRole("button", { name: "查看完整转录（9 段）" }));

  expect(screen.getByText("上下文片段 0")).toBeTruthy();
  const sourceLink = screen.getByRole("link", { name: /打开原视频/ });
  expect(sourceLink.getAttribute("href")).toBe(
    "https://www.bilibili.com/video/BV1TEST?t=42",
  );
});

test("closes with Escape", async () => {
  const user = userEvent.setup();
  const onClose = vi.fn();
  render(
    <EvidenceDrawer
      videoId="video-1"
      videoTitle="学习方法"
      sourceUrl={null}
      startSeconds={42}
      onClose={onClose}
    />,
  );

  await screen.findByText("真正重要的是有效反馈。");
  await user.keyboard("{Escape}");

  expect(onClose).toHaveBeenCalledOnce();
});

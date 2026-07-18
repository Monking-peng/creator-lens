"use client";

import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CircleDashed,
  Clock3,
  LoaderCircle,
  PauseCircle,
  Play,
  RefreshCw,
  Sparkles,
  TriangleAlert,
  Video,
} from "lucide-react";
import { useMemo, useState } from "react";

import { api } from "@/lib/api";
import type { Project, VideoItem } from "@/lib/types";

const stageLabels: Record<string, string> = {
  discover: "读取视频信息",
  acquire: "获取字幕或音频",
  normalize: "整理内容",
  transcribe: "识别语音",
  segment: "定位原视频时间",
  extract: "整理观点",
  index: "准备搜索",
  ready: "处理完成",
};

type ProcessingViewProps = {
  project: Project;
  videos: VideoItem[];
  onRefresh: () => void;
  onOpenProfile: () => void;
  onOpenAsk: () => void;
  onCancelProcessing: () => void;
  onResumeProcessing: () => void;
};

export function ProcessingView({ project, videos, onRefresh, onOpenProfile, onOpenAsk, onCancelProcessing, onResumeProcessing }: ProcessingViewProps) {
  const [retrying, setRetrying] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);
  const [showAllVideos, setShowAllVideos] = useState(false);
  const overallProgress = useMemo(() => {
    if (!videos.length) return 0;
    return Math.round(videos.reduce((sum, video) => sum + video.progress, 0) / videos.length);
  }, [videos]);
  const active = videos.filter((video) => video.status === "processing").length;
  const queued = videos.filter((video) => video.status === "queued").length;
  const ready = videos.filter((video) => video.status === "ready").length;
  const failed = videos.filter((video) => video.status === "failed").length;
  const defaultVideos = defaultVideoSelection(videos);
  const visibleVideos = showAllVideos ? videos : defaultVideos;
  const canToggleVideos = videos.length > defaultVideos.length;

  async function retry(videoId: string) {
    setRetrying(videoId);
    setRetryError(null);
    try {
      await api.retryVideo(videoId);
      onRefresh();
    } catch (caught) {
      setRetryError(caught instanceof Error ? caught.message : "重试失败，请检查素材后再试");
    } finally {
      setRetrying(null);
    }
  }

  return (
    <div className="view-stack">
      <section className="view-heading processing-heading">
        <div>
          <p className="section-index">01 / 内容整理</p>
          <h1>让每一条视频，<br />变成可检索的证据。</h1>
          <p className="view-lead">{projectProgressMessage(project, videos)}</p>
        </div>
        <div className="progress-orbit" style={{ "--progress": `${overallProgress * 3.6}deg` } as React.CSSProperties}>
          <div><strong>{overallProgress}%</strong><span>整体进度</span></div>
        </div>
      </section>

      <section className="runtime-strip" aria-label="处理概况">
        <RuntimeMetric icon={CheckCircle2} value={`${ready}/${videos.length}`} label="已完成" />
        <RuntimeMetric icon={LoaderCircle} value={String(active)} label="处理中" />
        <RuntimeMetric icon={Clock3} value={String(queued)} label="等待处理" />
      </section>

      {project.status === "awaiting_profile_confirmation" && (
        <section className="next-step-banner">
          <span className="banner-icon"><Sparkles size={22} aria-hidden="true" /></span>
          <div><strong>代表性视频已经读完</strong><p>请先看看博主画像是否准确，再继续整理其余内容。</p></div>
          <button type="button" onClick={onOpenProfile}>确认博主画像<ArrowRight size={17} /></button>
        </section>
      )}

      {project.status === "ready" && (
        <section className="next-step-banner is-ready">
          <span className="banner-icon"><CheckCircle2 size={22} aria-hidden="true" /></span>
          <div><strong>知识档案已经可以使用</strong><p>你可以查看观点资料库，或直接开始一次带证据的问答。</p></div>
          <button type="button" onClick={onOpenAsk}>开始提问<ArrowRight size={17} /></button>
        </section>
      )}

      {project.status === "ready_with_errors" && (
        <section className="next-step-banner">
          <span className="banner-icon"><TriangleAlert size={22} aria-hidden="true" /></span>
          <div>
            <strong>档案已经可以使用，但仍有素材未完成</strong>
            <p>{ready} 条已完成{failed ? `，${failed} 条需要重试或更换素材` : "，其余素材仍待处理"}。</p>
          </div>
          <button type="button" onClick={onOpenAsk}>使用现有档案<ArrowRight size={17} /></button>
        </section>
      )}

      {project.status === "cancelled" && (
        <section className="next-step-banner">
          <span className="banner-icon"><PauseCircle size={22} aria-hidden="true" /></span>
          <div><strong>处理已停止</strong><p>现有结果会保留；继续后只处理尚未完成的素材。</p></div>
          <button type="button" onClick={onResumeProcessing}><Play size={17} />继续处理</button>
        </section>
      )}

      <section className="content-section">
        <div className="section-heading-row">
          <div>
            <p className="mini-kicker">视频状态</p>
            <h2>{ready === videos.length && videos.length ? `${videos.length} 条视频已整理完成` : "处理进度"}</h2>
          </div>
          <div className="processing-actions">
            {(["draft", "discovering", "profiling", "processing"].includes(project.status)) && (
              <button type="button" className="quiet-action danger-action" onClick={onCancelProcessing}><PauseCircle size={15} />停止处理</button>
            )}
            <button type="button" className="quiet-action" onClick={onRefresh}><RefreshCw size={15} />刷新状态</button>
          </div>
        </div>

        {retryError && <div className="inline-error" role="alert"><TriangleAlert size={17} />{retryError}</div>}

        {videos.length ? (
          <div className="video-queue" id="video-status-list">
            {visibleVideos.map((video) => {
              const index = videos.findIndex((item) => item.id === video.id);
              return (
                <article className="video-row" key={video.id}>
                  <div className="video-index">{String(index + 1).padStart(2, "0")}</div>
                  <div className={`video-state-icon is-${video.status}`}>
                    {video.status === "ready" ? <CheckCircle2 size={19} /> : video.status === "failed" ? <TriangleAlert size={19} /> : video.status === "processing" ? <LoaderCircle className="spin" size={19} /> : <CircleDashed size={19} />}
                  </div>
                  <div className="video-copy">
                    <div className="video-title-line">
                      <strong>{video.title}</strong>
                    </div>
                    <p>{videoSummary(video)}</p>
                    <div className="row-progress"><i style={{ width: `${video.progress}%` }} /></div>
                  </div>
                  <div className="video-meta">
                    <StatusLabel status={video.status} stage={video.stage} />
                    {video.status === "failed" && (
                      <button type="button" onClick={() => void retry(video.id)} disabled={retrying === video.id}>
                        {retrying === video.id ? "重试中" : "重试"}
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="empty-panel"><Video size={26} /><strong>正在读取视频目录</strong><span>发现的素材会依次出现在这里。</span></div>
        )}

        {canToggleVideos && (
          <div className="video-list-toggle">
            <button
              type="button"
              aria-controls="video-status-list"
              aria-expanded={showAllVideos}
              onClick={() => setShowAllVideos((current) => !current)}
            >
              {showAllVideos ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
              {showAllVideos ? "收起列表" : `查看其余 ${videos.length - defaultVideos.length} 条视频`}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function RuntimeMetric({ icon: Icon, value, label }: { icon: typeof Video; value: string; label: string }) {
  return <div className="runtime-metric"><Icon size={18} aria-hidden="true" /><strong>{value}</strong><span>{label}</span></div>;
}

function StatusLabel({ status, stage }: { status: string; stage: string }) {
  const label = status === "ready" ? "完成" : status === "failed" ? "需处理" : status === "processing" ? stageLabels[stage] ?? "处理中" : "等待";
  return <span className={`status-label is-${status}`}>{label}</span>;
}

function videoSummary(video: VideoItem) {
  if (video.error_message) return "这条素材未能处理完成，请重试或更换素材";
  if (video.status === "ready") return "已整理完成，可在资料库查看观点与出处";
  return stageLabels[video.stage] ?? "等待开始";
}

function projectProgressMessage(project: Project, videos: VideoItem[]) {
  const active = videos.filter((video) => video.status === "processing").length;
  const queued = videos.filter((video) => video.status === "queued").length;
  const ready = videos.filter((video) => video.status === "ready").length;
  const failed = videos.filter((video) => video.status === "failed").length;
  if (project.status === "ready") return "全部内容已整理完成。现在可以在资料库中查看观点、出处和对应视频时间。";
  if (project.status === "cancelled") return "处理已经停止，现有转录、观点和证据均已保留。";
  if (project.status === "ready_with_errors") return `现有 ${ready} 条视频已经可以检索${failed ? `，另有 ${failed} 条处理失败` : "，仍有素材待补充"}。系统不会把部分完成误报成全部完成。`;
  if (project.status === "awaiting_profile_confirmation") return "代表性视频已经整理完成。确认博主画像后，会继续整理其余内容。";
  if (active > 0) return `正在整理 ${active} 条视频${queued > 0 ? `，另有 ${queued} 条等待处理` : ""}。完成后可以查看观点、出处和对应视频时间。`;
  if (videos.length > 0) return "视频已经进入处理队列。完成后可以在资料库中查看观点与出处。";
  return "正在读取视频目录，发现的内容会依次出现在下方。";
}

function defaultVideoSelection(videos: VideoItem[]) {
  const unfinished = videos.filter((video) => video.status !== "ready");
  if (unfinished.length) {
    const completedPreview = videos
      .filter((video) => video.status === "ready")
      .slice(0, Math.max(0, 3 - unfinished.length));
    return [...unfinished, ...completedPreview];
  }
  return videos.slice(0, 3);
}

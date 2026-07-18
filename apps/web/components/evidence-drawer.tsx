"use client";

import { ExternalLink, FileText, LoaderCircle, Timer, TriangleAlert, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { api, API_BASE_URL } from "@/lib/api";
import type { TranscriptResponse } from "@/lib/types";
import { formatTimestamp, withVideoTimestamp } from "@/lib/video-url";

type EvidenceDrawerProps = {
  videoId: string;
  videoTitle: string;
  sourceUrl: string | null;
  startSeconds: number | null;
  onClose: () => void;
};

export function EvidenceDrawer({
  videoId,
  videoTitle,
  sourceUrl,
  startSeconds,
  onClose,
}: EvidenceDrawerProps) {
  const [transcript, setTranscript] = useState<TranscriptResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let active = true;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    api.getTranscript(videoId)
      .then((data) => active && setTranscript(data))
      .catch((caught) => active && setError(caught instanceof Error ? caught.message : "原文读取失败"));
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      active = false;
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [onClose, videoId]);

  const anchorIndex = useMemo(() => {
    if (!transcript?.segments.length || startSeconds === null) return 0;
    const containing = transcript.segments.findIndex((segment) => {
      const start = segment.start_seconds ?? 0;
      const end = segment.end_seconds ?? start;
      return startSeconds >= start && startSeconds <= end;
    });
    if (containing >= 0) return containing;
    return transcript.segments.reduce((best, segment, index, items) => {
      const distance = Math.abs((segment.start_seconds ?? 0) - startSeconds);
      const bestDistance = Math.abs((items[best].start_seconds ?? 0) - startSeconds);
      return distance < bestDistance ? index : best;
    }, 0);
  }, [startSeconds, transcript]);

  const visibleSegments = useMemo(() => {
    if (!transcript) return [];
    if (showAll) return transcript.segments;
    return transcript.segments.slice(Math.max(0, anchorIndex - 3), anchorIndex + 4);
  }, [anchorIndex, showAll, transcript]);

  return (
    <div className="evidence-drawer-backdrop" onMouseDown={onClose}>
      <dialog className="evidence-drawer" open aria-modal="true" aria-labelledby="evidence-drawer-title" onMouseDown={(event) => event.stopPropagation()}>
        <header>
          <div>
            <span><FileText size={16} />证据上下文</span>
            <h2 id="evidence-drawer-title">{videoTitle}</h2>
          </div>
          <button type="button" aria-label="关闭证据上下文" onClick={onClose} autoFocus><X size={20} /></button>
        </header>

        <p className="evidence-drawer-intro">这里展示数据库中保留的原始转录。AI 回答没有使用的前后文也会一起显示，便于判断是否断章取义。</p>

        {error && <div className="inline-error" role="alert"><TriangleAlert size={17} />{error}</div>}
        {!transcript && !error && <div className="drawer-loader"><LoaderCircle className="spin" size={22} />正在读取原文…</div>}

        {transcript && (
          <>
            <div className="transcript-context" aria-label="原始转录内容">
              {visibleSegments.map((segment) => {
                const highlighted = transcript.segments[anchorIndex]?.id === segment.id;
                return (
                  <article key={segment.id} className={highlighted ? "is-highlighted" : ""}>
                    <span>{segment.start_seconds !== null ? formatTimestamp(segment.start_seconds) : "文本"}</span>
                    <p>{segment.text}</p>
                  </article>
                );
              })}
            </div>
            {transcript.segments.length > 7 && (
              <button className="drawer-expand" type="button" onClick={() => setShowAll((current) => !current)}>
                {showAll ? "只看引用附近" : `查看完整转录（${transcript.segments.length} 段）`}
              </button>
            )}
          </>
        )}

        <footer>
          <span>原文由系统保留，画像和观点纠错不会覆盖这里。</span>
          <div>
            {sourceUrl && <a href={withVideoTimestamp(sourceUrl, startSeconds)} target="_blank" rel="noreferrer"><Timer size={14} />打开原视频<ExternalLink size={14} /></a>}
            {!sourceUrl && transcript?.source_available && <a href={`${API_BASE_URL}/videos/${videoId}/source`} target="_blank" rel="noreferrer"><FileText size={14} />打开上传原文件<ExternalLink size={14} /></a>}
          </div>
        </footer>
      </dialog>
    </div>
  );
}

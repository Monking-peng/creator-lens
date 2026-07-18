"use client";

import { CheckCircle2, CircleGauge, LoaderCircle, ShieldCheck, TriangleAlert, XCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { EvaluationReport, Project } from "@/lib/types";

export function EvaluationView({ project }: { project: Project }) {
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api.evaluation(project.id)
      .then((data) => active && setReport(data))
      .catch((caught) => active && setError(caught instanceof Error ? caught.message : "质量检查失败，请重试"))
      .finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [project.id]);

  if (loading) return <div className="view-loader"><LoaderCircle className="spin" size={26} /><span>正在检查档案质量…</span></div>;
  if (error) return <div className="empty-state-page"><TriangleAlert size={34} /><h1>质量检查没有完成</h1><p>{error}</p></div>;
  if (!report) return <div className="empty-state-page"><CircleGauge size={34} /><h1>质量报告暂时不可用</h1></div>;

  const visibleChecks = report.checks.filter((check) => VISIBLE_CHECKS.has(check.name));
  const visibleScore = visibleChecks.reduce((sum, check) => sum + check.score, 0) / Math.max(visibleChecks.length, 1);
  const archiveReady = visibleScore >= 0.95;

  return (
    <div className="view-stack evaluation-view">
      <section className="view-heading compact-heading">
        <div>
          <p className="section-index">05 / 档案质量</p>
          <h1>{archiveReady ? <>这份档案，<br />已经准备好了。</> : <>这份档案，<br />还在完善中。</>}</h1>
          <p className="view-lead">检查视频是否处理完整、观点是否可用，以及每条内容能否回到原视频定位。</p>
        </div>
        <div className="score-seal" style={{ "--score": `${visibleScore * 360}deg` } as React.CSSProperties}>
          <div><strong>{Math.round(visibleScore * 100)}%</strong><span>档案完整度</span></div>
        </div>
      </section>

      <section className="evaluation-grid">
        {visibleChecks.map((check) => {
          const Icon = check.status === "passed" ? CheckCircle2 : check.status === "warning" ? TriangleAlert : XCircle;
          return (
            <article key={check.name} className={`evaluation-card is-${check.status}`}>
              <div><Icon size={21} /><span>{check.status === "passed" ? "通过" : check.status === "warning" ? "注意" : "失败"}</span></div>
              <strong>{displayCheckValue(check.name, check.detail, project)}</strong>
              <h2>{displayCheckName(check.name)}</h2>
              <p>{displayCheckDetail(check.name)}</p>
              <i><span style={{ width: `${check.score * 100}%` }} /></i>
            </article>
          );
        })}
      </section>

      <section className="quality-meaning" aria-label="档案完整度说明">
        <span><ShieldCheck size={21} aria-hidden="true" /></span>
        <div>
          <strong>完整度只说明资料是否整理齐全，不代表博主的观点一定正确。</strong>
          <p>需要判断观点时，请通过资料库中的出处回到原视频核对。</p>
        </div>
      </section>
    </div>
  );
}

const VISIBLE_CHECKS = new Set([
  "素材处理覆盖率",
  "观点证据可用性",
  "时间戳覆盖率",
  "处理稳定性",
]);

function displayCheckName(name: string) {
  const labels: Record<string, string> = {
    素材处理覆盖率: "视频处理",
    观点证据可用性: "可用观点",
    时间戳覆盖率: "视频定位",
    处理稳定性: "处理失败",
  };
  return labels[name] ?? name;
}

function displayCheckValue(name: string, detail: string, project: Project) {
  if (name === "素材处理覆盖率") return `${project.ready_videos} / ${project.total_videos}`;
  if (name === "处理稳定性") return `${project.failed_videos} 条`;
  if (name === "观点证据可用性") return `${detail.match(/\d+/)?.[0] ?? 0} 条`;
  if (name === "时间戳覆盖率") return detail.match(/\d+\/\d+/)?.[0].replace("/", " / ") ?? "—";
  return "—";
}

function displayCheckDetail(name: string) {
  const labels: Record<string, string> = {
    素材处理覆盖率: "视频已经完成整理",
    观点证据可用性: "可以搜索和引用",
    时间戳覆盖率: "可以跳回原视频时间",
    处理稳定性: "没有处理失败",
  };
  return labels[name] ?? "档案状态已更新";
}

"use client";

import {
  Activity,
  BookOpenText,
  BotMessageSquare,
  ChevronDown,
  CircleGauge,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import type { ReactNode } from "react";

import type { Project, ViewName } from "@/lib/types";

const navigation: Array<{
  id: ViewName;
  step: string;
  label: string;
  detail: string;
  icon: typeof Activity;
}> = [
  { id: "processing", step: "01", label: "处理", detail: "视频进度", icon: Activity },
  { id: "profile", step: "02", label: "画像", detail: "理解博主", icon: Sparkles },
  { id: "library", step: "03", label: "资料库", detail: "观点与出处", icon: BookOpenText },
  { id: "ask", step: "04", label: "问答", detail: "有出处回答", icon: BotMessageSquare },
  { id: "evaluation", step: "05", label: "质量", detail: "档案完整度", icon: CircleGauge },
];

type StudioShellProps = {
  project: Project;
  projects: Project[];
  view: ViewName;
  online: boolean;
  onViewChange: (view: ViewName) => void;
  onProjectChange: (projectId: string) => void;
  onNewProject: () => void;
  onDeleteProject: () => void;
  children: ReactNode;
};

export function StudioShell({
  project,
  projects,
  view,
  online,
  onViewChange,
  onProjectChange,
  onNewProject,
  onDeleteProject,
  children,
}: StudioShellProps) {
  const isAvailable = (target: ViewName) => {
    if (target === "profile") return project.profile_status !== "missing";
    if (["library", "ask", "evaluation"].includes(target)) return project.ready_videos > 0;
    return true;
  };

  return (
    <main className="studio-shell">
      <a className="skip-link" href="#studio-main">跳到主要内容</a>

      <aside className="studio-rail" aria-label="CreatorLens工作台导航">
        <div className="studio-brand">
          <div className="brand-mark" aria-hidden="true">CL</div>
          <div className="studio-brand-copy">
            <strong>CreatorLens</strong>
            <span>创作者证据工作台</span>
          </div>
        </div>

        <p className="studio-nav-label">工作流程</p>
        <nav className="studio-nav">
          {navigation.map(({ id, step, label, detail, icon: Icon }) => {
            const available = isAvailable(id);
            const active = view === id;
            return (
              <button
                key={id}
                type="button"
                className={`studio-nav-item ${active ? "is-active" : ""}`}
                aria-current={active ? "page" : undefined}
                aria-label={`${step} ${label}：${detail}`}
                disabled={!available}
                title={available ? `${label} · ${detail}` : "完成前序步骤后开放"}
                onClick={() => onViewChange(id)}
              >
                <span className="studio-nav-icon"><Icon size={19} aria-hidden="true" /></span>
                <span className="studio-nav-copy">
                  <small>{step}</small>
                  <strong>{label}</strong>
                  <em>{detail}</em>
                </span>
              </button>
            );
          })}
        </nav>

        <div className="rail-trust">
          <ShieldCheck size={18} aria-hidden="true" />
          <div><strong>观点可追溯</strong><span>保留原视频与对应时间</span></div>
        </div>
      </aside>

      <section className="studio-workspace">
        <header className="studio-topbar">
          <div className="project-identity">
            <p className="eyebrow">当前博主档案</p>
            <div className="project-switcher">
              <select
                aria-label="当前博主档案"
                value={project.id}
                onChange={(event) => onProjectChange(event.target.value)}
              >
                {projects.map((item) => (
                  <option key={item.id} value={item.id}>{item.display_name}</option>
                ))}
              </select>
              <ChevronDown size={16} aria-hidden="true" />
            </div>
          </div>
          <div className="topbar-actions">
            {!online && <span className="service-state is-offline"><i /> 服务连接异常</span>}
            <button type="button" className="quiet-action" aria-label="新建博主档案" onClick={onNewProject}>
              <Plus size={16} aria-hidden="true" /> 新建档案
            </button>
            <button type="button" className="quiet-action danger-action" aria-label="删除当前博主档案" onClick={onDeleteProject}>
              <Trash2 size={16} aria-hidden="true" /> 删除
            </button>
          </div>
        </header>

        <div className="studio-content" id="studio-main" tabIndex={-1}>{children}</div>

        <footer className="footer-line studio-footer">
          <span><ShieldCheck size={14} aria-hidden="true" />AI 整理内容均可回到原视频核对。</span>
        </footer>
      </section>
    </main>
  );
}

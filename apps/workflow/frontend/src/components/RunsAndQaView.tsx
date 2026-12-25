import React, { useState } from 'react'
import {
  Activity,
  CheckCircle2,
  CloudDownload,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react'
import { api } from '../api'
import type { LegacyJob, WorkflowRun } from '../types'

interface Props {
  runs: WorkflowRun[]
  legacyJobs: LegacyJob[]
  onRefresh: () => Promise<void>
  onPreviewImage: (url: string, title: string) => void
  onToast: (msg: string, isErr?: boolean) => void
}

export function RunsAndQaView({ runs, legacyJobs, onRefresh, onPreviewImage, onToast }: Props) {
  const [qaRunningId, setQaRunningId] = useState<string | null>(null)
  const [recoveringId, setRecoveringId] = useState<string | null>(null)

  const handleRunLegacyQa = async (jobId: string) => {
    setQaRunningId(jobId)
    try {
      onToast('已启动本地模型强制 QA-1..QA-6 逐帧审查，请稍候...')
      const res = await api.runJobQa(jobId)
      if (res.auto_packaged) {
        onToast('本地模型 6 关全 PASS！已自动无损封装 iPhone 18 Pro 元数据入库')
      } else {
        onToast('本地模型验收未通过，已自动拦截并沉淀避坑记录', true)
      }
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '本地模型 QA 执行失败', true)
    } finally {
      setQaRunningId(null)
    }
  }

  const handleRecover = async (jobId: string) => {
    setRecoveringId(jobId)
    try {
      await api.recoverJobFromMuse(jobId)
      onToast('已从 Muse 云端取回成片并触发本地模型验收')
      await onRefresh()
    } catch (err: any) {
      onToast(err.message || '云端取回失败', true)
    } finally {
      setRecoveringId(null)
    }
  }

  return (
    <div className="library-view h-full flex flex-col overflow-hidden bg-muted">
      {/* Header */}
      <div className="shrink-0 p-5 border-b border-border bg-card flex items-center justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-lg font-semibold text-foreground flex items-center gap-2">
            <Activity className="w-5 h-5 text-info" />
            运行与验收
          </h1>

        </div>
        <button
          type="button"
          onClick={() => onRefresh()}
          className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-card hover:bg-accent text-foreground border border-border text-xs"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          刷新
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-5 space-y-6">
        {/* Workflow Runs */}
        <section className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            工作流 ({runs.length})
          </h2>
          {runs.length === 0 ? (
            <div className="rounded-xl bg-card border border-border p-6 text-center text-xs text-muted-foreground">
              尚未运行节点工作流，可在『工作流画布』点击运行后查看全链路节点产出与模型验收报告
            </div>
          ) : (
            runs.map((run) => {
              const qa = run.qa_report?.qa
              const gateDetails = qa?.gate_details as Record<string, { passed: boolean; raw: string }> | undefined
              return (
                <details key={run.id} className="run-row">
                  <summary>
                    {run.status === 'running' ? <Loader2 className="animate-spin text-info" />
                      : run.status === 'completed' ? <CheckCircle2 className="text-success" />
                      : <XCircle className={run.status === 'failed' ? 'text-danger' : 'text-muted-foreground'} />}
                    <span className="text-sm font-medium truncate">{run.workflow_name}</span>
                    <span className="text-xs shrink-0">{({ running: '运行中', completed: '完成', failed: '失败', cancelled: '已取消' })[run.status] || run.status}</span>
                    <time className="ml-auto text-xs text-muted-foreground shrink-0" dateTime={run.created_at} title={run.created_at}>
                      {run.created_at.slice(5,16).replace('T',' ')}
                    </time>
                    {run.error && <span className="error-preview">{run.error}</span>}
                  </summary>
                  <div className="space-y-3 pt-3">
                    <p className="font-mono text-xs text-muted-foreground">{run.id} · {run.created_at}</p>
                  {run.error && (
                    <div className="rounded-lg bg-danger/15 border border-danger/20 px-3 py-2 text-xs text-danger">
                      {run.error}
                    </div>
                  )}

                  {/* Per-node status chips */}
                  <div className="flex items-center gap-1.5 flex-wrap">
                    {Object.entries(run.node_states || {}).map(([nid, ns]) => (
                      <span
                        key={nid}
                        className={`px-2 py-0.5 rounded-md text-xs font-mono border ${
                          ns.status === 'success'
                            ? 'bg-success/8 text-success border-success/20'
                            : ns.status === 'failed'
                              ? 'bg-danger/8 text-danger border-danger/20'
                              : ns.status === 'running'
                                ? 'bg-info/8 text-info border-info/20'
                                : 'bg-muted text-muted-foreground border-border'
                        }`}
                      >
                        {nid}: {ns.status}
                        {ns.duration_sec ? ` (${ns.duration_sec}s)` : ''}
                      </span>
                    ))}
                  </div>

                  {gateDetails && (
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2 pt-1">
                      {Object.entries(gateDetails).map(([g, info]) => (
                        <div
                          key={g}
                          className={`rounded-lg p-2.5 border text-xs flex items-start gap-2 ${
                            info.passed
                              ? 'bg-success/15 border-success/20 text-success'
                              : 'bg-danger/15 border-danger/20 text-danger'
                          }`}
                        >
                          {info.passed ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-success shrink-0 mt-0.5" />
                          ) : (
                            <XCircle className="w-3.5 h-3.5 text-danger shrink-0 mt-0.5" />
                          )}
                          <div>
                            <div className="font-mono font-semibold">{g}</div>
                            <div className="text-foreground mt-0.5 leading-relaxed">{info.raw}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {run.final_video_url && (
                    <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-border">
                      <video
                        src={run.final_video_url}
                        controls
                        className="max-w-full h-40 rounded-lg bg-black border border-success/20"
                      />
                      {run.qa_report?.qa_sheet_url && (
                        <img
                          src={run.qa_report.qa_sheet_url}
                          alt="QA 拼图"
                          onClick={() => onPreviewImage(run.qa_report!.qa_sheet_url, `${run.id} · 2fps QA 拼图`)}
                          className="cursor-pointer max-w-full h-40 rounded-lg border border-border object-cover"
                        />
                      )}
                    </div>
                  )}
                  </div>
                </details>
              )
            })
          )}
        </section>

        {/* Legacy / Pull Jobs */}
        {legacyJobs.length > 0 && (
          <section className="space-y-3">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              历史与一键拉取任务 ({legacyJobs.length})
            </h2>
            {legacyJobs.map((j) => {
              const qa = j.gemini_qa
              return (
                <div key={j.id} className="rounded-2xl bg-card border border-border p-4 space-y-3">
                  <div className="flex items-center justify-between gap-3 flex-wrap">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-xs font-medium border ${
                          j.status === 'approved'
                            ? 'bg-success/8 text-success border-success/20'
                            : j.status === 'qa_failed' || j.status === 'failed'
                              ? 'bg-danger/8 text-danger border-danger/20'
                              : 'bg-warning/8 text-warning border-warning/20'
                        }`}
                      >
                        {j.status === 'qa_pending' ? '待本地模型验收' : j.status}
                      </span>
                      <span className="text-sm font-semibold text-foreground truncate">{j.candidate_title}</span>
                      <span className="text-xs font-mono text-muted-foreground">{j.id}</span>
                    </div>

                    <div className="flex items-center gap-2">
                      {!j.raw_video && (
                        <button
                          type="button"
                          disabled={recoveringId === j.id}
                          onClick={() => handleRecover(j.id)}
                          className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-info/8 hover:bg-info/15 text-info border border-info/20 text-xs"
                        >
                          {recoveringId === j.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <CloudDownload className="w-3.5 h-3.5" />
                          )}
                          从 Muse 云端取回成片
                        </button>
                      )}
                      {j.raw_video && j.status !== 'approved' && (
                        <button
                          type="button"
                          disabled={qaRunningId === j.id}
                          onClick={() => handleRunLegacyQa(j.id)}
                          className="cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-primary hover:bg-primary/85 text-primary-foreground text-xs font-semibold disabled:opacity-40"
                        >
                          {qaRunningId === j.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <ShieldCheck className="w-3.5 h-3.5" />
                          )}
                          模型验收
                        </button>
                      )}
                    </div>
                  </div>

                  {j.error && (
                    <div className="rounded-lg bg-danger/15 border border-danger/20 px-3 py-2 text-xs text-danger flex items-start gap-2">
                      <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5 text-danger" />
                      <span>{j.error}</span>
                    </div>
                  )}

                  <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    {j.ref_video_url && (
                      <div className="space-y-1">
                        <div className="text-xs text-muted-foreground">原片参考</div>
                        <video src={j.ref_video_url} controls className="w-full max-h-56 rounded-lg bg-black" />
                      </div>
                    )}
                    {j.raw_video_url && (
                      <div className="space-y-1">
                        <div className="text-xs text-muted-foreground">生成原片</div>
                        <video src={j.raw_video_url} controls className="w-full max-h-56 rounded-lg bg-black" />
                      </div>
                    )}
                    {j.qa_sheet_url && (
                      <div className="space-y-1">
                        <div className="text-xs text-muted-foreground">2fps 逐帧验收拼图（点击放大）</div>
                        <img
                          src={j.qa_sheet_url}
                          alt="QA 拼图"
                          onClick={() => onPreviewImage(j.qa_sheet_url, `${j.id} · 2fps QA 拼图`)}
                          className="cursor-pointer w-full max-h-56 object-cover rounded-lg border border-border"
                        />
                      </div>
                    )}
                  </div>

                  {qa?.scores && (
                    <div className="rounded-xl bg-background border border-border p-3 space-y-2 text-xs">
                      <div className="font-medium text-foreground">
                        本地模型验收结论：{qa.passed ? '通过（已自动封装）' : '未通过（已拦截）'} · {qa.summary_zh}
                      </div>
                      <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                        {Object.entries(qa.scores as Record<string, string>).map(([k, v]) => (
                          <div key={k} className="rounded bg-card border border-border p-2 text-xs">
                            <span className="font-mono font-semibold text-info mr-1">{k}:</span>
                            <span className="text-foreground">{v}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </section>
        )}
      </div>
    </div>
  )
}

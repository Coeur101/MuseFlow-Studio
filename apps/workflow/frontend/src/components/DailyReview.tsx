import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Film, Pause, Play } from 'lucide-react'

const labels = {
  planning: '写分镜', queued: '排队中', starting: '提交中', running: '生成中',
  qa: '验收中', ready: '待审片', rejected: '未通过', failed: '失败',
}

interface Entry {
  rank: number
  title: string
  video_id: string
  url: string
  status: keyof typeof labels
  video?: string
  analysis: string
  score: number
  look?: string
  beats?: string[]
  technique?: string
  error?: string
  summary?: string
  task_id?: string
}

interface Batch {
  items: Entry[]
  methods: { url: string; score: number; accepted?: boolean; rule?: string; reason?: string }[]
  date: string
  dates: string[]
  today: string
  trend: string
  paused: boolean
  error: string
  sync: { date?: string; error?: string }
}

export function DailyReview({ close }: { close: () => void }) {
  const [day, setDay] = useState('')
  const [batch, setBatch] = useState<Batch>()
  const [index, setIndex] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let active = true
    let timer: number
    async function refresh() {
      try {
        const res = await fetch('/api/daily?date=' + encodeURIComponent(day))
        if (!res.ok) throw new Error()
        const data: Batch = await res.json()
        if (active) { setBatch(data); setError('') }
      } catch {
        if (active) setError('暂时无法连接工作台，稍后自动刷新')
      } finally {
        if (active) timer = window.setTimeout(refresh, 8000)
      }
    }
    refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [day, busy])

  async function toggle() {
    if (!batch || busy) return
    setBusy(true)
    try {
      const res = await fetch('/api/daily/pause', {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-MuseFlow': 'daily' },
        body: JSON.stringify({ paused: !batch.paused }),
      })
      if (!res.ok) throw new Error()
    } catch { setError('队列状态更改失败') }
    finally { setBusy(false) }
  }

  const rows = batch?.items || []
  const entry = rows[index]
  const ready = rows.filter(r => r.status === 'ready').length
  const videos = rows.filter(r => r.video).length
  const warn = error || batch?.error || (batch?.sync?.date === batch?.date && batch?.sync?.error)
  return <section className="daily-review h-full overflow-y-auto bg-muted text-foreground">
    <div className="bg-card border-b border-border flex flex-wrap items-center gap-3 px-5 py-4">
      <button onClick={close} className="tool" aria-label="返回抖音选片"><ArrowLeft size={17}/></button>
      <h1 className="text-lg font-semibold">每日审片</h1>
      {batch && <select aria-label="选择日报日期" value={day} className="border border-border bg-card px-2 py-1 rounded-md text-sm"
        onChange={e => { setIndex(0); setDay(e.target.value) }}>
        <option value="">今天 · {batch.today}</option>
        {batch.dates.filter(d => d !== batch.today).map(d => <option key={d}>{d}</option>)}
      </select>}
      <span className="text-sm text-muted-foreground tabular-nums">已回传 {videos} / {rows.length}　agy 通过 {ready}</span>
      {batch && <button disabled={busy} onClick={toggle} className="ml-auto flex gap-1.5 items-center text-sm rounded-lg px-3 py-2 border border-border hover:bg-muted">
        {batch.paused ? <Play size={14}/> : <Pause size={14}/>}
        {batch.paused ? '继续提交' : '暂停后续提交'}
      </button>}
    </div>
    {warn && <p role="alert" className="px-5 pt-4 text-danger text-sm">{warn}</p>}
    {batch?.paused && <p className="px-5 pt-4 text-warning text-sm">自动提交已暂停，已受理的任务仍会继续。暂停设置跨日保留。</p>}
    {!entry ? <div className="p-10 text-muted-foreground text-sm">{batch ? '等待当日合并报和 agy 分析，页面会自动刷新。' : '正在读取工作流…'}</div> :
    <div className="daily-layout p-4 grid gap-4 items-start">
      <div className="rounded-xl bg-card border border-border overflow-hidden">
        <div className="px-4 py-3 font-semibold text-sm border-b border-border">抖音 Top 10</div>
        <div className="daily-list">
          {rows.map((r,i) => <button type="button" key={r.video_id} onClick={() => setIndex(i)}
            aria-pressed={index === i}
            className={'flex w-full items-center text-left gap-2 px-3 py-3 border-l-[3px] ' + (index === i ? 'bg-info/8 border-info' : 'border-transparent hover:bg-muted')}>
            <span className="text-muted-foreground font-mono text-xs">{String(i+1).padStart(2,'0')}</span>
            <span className="truncate flex-1 text-[13px]" title={r.title}>{r.title}</span>
            <span className={'text-xs shrink-0 ' + (r.status === 'ready' ? 'text-success' : r.error ? 'text-danger' : r.status === 'queued' ? 'text-muted-foreground' : 'text-info')}>{labels[r.status]}</span>
          </button>)}
        </div>
      </div>
      <div className="min-w-0">
        <div className="daily-player rounded-xl bg-zinc-950 text-white overflow-hidden mx-auto flex items-center justify-center">
          {entry.video ? <video key={entry.video} controls playsInline preload="metadata" className="w-full h-full object-contain" src={entry.video}/> :
            <div className="text-center p-6">
              <Film className="mx-auto mb-4 opacity-50" size={28}/>
              <div className="text-lg font-semibold">{labels[entry.status]}</div>
              <div className="text-sm text-zinc-400 mt-2">{entry.error ? '请查看任务详情' : '5 秒 · 9:16 · Muse Video 2.0'}</div>
            </div>}
        </div>
        <div className="flex justify-between items-center py-3 text-sm">
          <button className="disabled:opacity-30" disabled={!index} onClick={() => setIndex(index-1)}>上一条</button>
          <span className="font-mono text-xs">{index+1} / {rows.length}</span>
          <button className="disabled:opacity-30" disabled={index+1===rows.length} onClick={() => setIndex(index+1)}>下一条</button>
        </div>
      </div>
      <div className="bg-card border border-border rounded-xl p-5 space-y-4 min-w-0 text-[13px] leading-relaxed">
        <div>
          <div className="flex gap-2 justify-between text-xs text-muted-foreground mb-2">
            <span>AI 复刻分 {entry.score} / 10</span>
            <a className="inline-flex gap-1 text-info items-center" target="_blank" rel="noreferrer" href={entry.url}>抖音原片 <ArrowUpRight size={14}/></a>
          </div>
          <h2 className="font-semibold text-base mb-2">{entry.title}</h2>
          <p className="text-muted-foreground">{entry.analysis}</p>
        </div>
        {(entry.summary || entry.error) && <div className={'break-words rounded-lg p-3 ' + (entry.error ? 'bg-danger/5 text-danger' : 'bg-success/5 text-success')}>
          <h3 className="font-semibold mb-1">{entry.summary ? 'agy 验收意见' : '运行异常'}</h3>
          {entry.summary || entry.error}
        </div>}
        {entry.look && <div><h3 className="font-semibold mb-1">造型与机位</h3>{entry.look}</div>}
        {entry.beats && <div><h3 className="font-semibold mb-2">逐秒动作</h3>{entry.beats.map((b,i) =>
          <div key={i} className="flex gap-3 border-t border-border py-1.5">
            <span className="text-info font-mono shrink-0">{i}–{i+1}s</span><span>{b.replace(/^第\d秒[，：、 ]?/, '')}</span>
          </div>)}</div>}
        {entry.technique && <div><h3 className="font-semibold mb-1">agy 应用的技巧</h3>{entry.technique}</div>}
        <details className="border-t border-border pt-3">
          <summary className="cursor-pointer font-semibold">X 方法评估 · {batch?.methods.length || 0} 条</summary>
          {batch?.methods.map(m => <div key={m.url} className="space-y-2 mt-3">
            <a className="text-info" href={m.url} target="_blank" rel="noreferrer">{m.score} 分 · {m.accepted == null ? '评估中' : m.accepted ? '已采纳' : '未采纳'} · 原帖</a>
            <p>{m.reason}</p>{m.accepted && <p className="text-muted-foreground">{m.rule}</p>}
          </div>)}
        </details>
        {entry.task_id && <p className="font-mono text-muted-foreground text-xs break-all">{entry.task_id}</p>}
      </div>
    </div>}
  </section>
}

export const OMNI = 'gemini-omni-1.2-flash'

export function VideoSettings({ model = 'muse-video-2.0', resolution = '720p', change }: {
  model?: string
  resolution?: string
  change: (model: string, resolution: string) => void
}) {
  const style = 'w-full rounded-lg bg-background border border-border px-2.5 py-2 text-foreground'
  return <div className="space-y-2 text-xs">
    <label className="block">视频模型
      <select className={style} value={model} onChange={e => change(e.target.value, resolution)}>
        <option value="muse-video-2.0">Muse Video 2.0</option>
        <option value={OMNI}>Google Flow · Omni Flash 1.2</option>
      </select>
    </label>
    {model === OMNI && <>
      <label className="block">生成分辨率
        <select className={style} value={resolution} onChange={e => change(model, e.target.value)}>
          <option>360p</option><option>720p</option>
        </select>
      </label>
      <p className="text-muted-foreground leading-relaxed">请先在服务管理中绑定 Flow 项目。超过 10 秒需要订阅，最长 15 秒。每次生成后，在专用窗口下载本次 MP4。</p>
    </>}
  </div>
}

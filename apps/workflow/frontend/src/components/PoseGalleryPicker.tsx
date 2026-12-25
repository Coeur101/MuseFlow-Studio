import React, { useEffect, useState } from 'react'
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Loader2,
  PersonStanding,
  Search,
  Shirt,
  UserPlus,
  Users,
} from 'lucide-react'
import { api } from '../api'
import type { PoseGalleryItem } from '../types'

interface Props {
  pinnedCostumes: PoseGalleryItem[]
  pinnedPoses: PoseGalleryItem[]
  onToggleCostume: (item: PoseGalleryItem) => void
  onTogglePose: (item: PoseGalleryItem) => void
  onImportCharacter: (item: PoseGalleryItem) => Promise<void>
  onPreviewImage: (url: string, title: string) => void
}

export function PoseGalleryPicker({
  pinnedCostumes,
  pinnedPoses,
  onToggleCostume,
  onTogglePose,
  onImportCharacter,
  onPreviewImage,
}: Props) {
  const [kind, setKind] = useState<'costume' | 'pose' | 'character'>('costume')
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [importingId, setImportingId] = useState('')
  const [items, setItems] = useState<PoseGalleryItem[]>([])
  const [total, setTotal] = useState(0)
  const [categories, setCategories] = useState<{ name: string; count: number }[]>([])

  const pageSize = 18

  useEffect(() => {
    let cancelled = false
    const timer = window.setTimeout(async () => {
      setLoading(true)
      try {
        const res = await api.searchPoseGallery({ kind, q: query.trim(), category, page, page_size: pageSize })
        if (!cancelled) {
          setItems(res.items || [])
          setTotal(res.total || 0)
          setCategories(res.categories || [])
        }
      } catch {
        // silent
      } finally {
        if (!cancelled) setLoading(false)
      }
    }, 180)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [kind, query, category, page])

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  return (
    <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
      {/* Kind tabs */}
      <div className="p-3 border-b border-border space-y-2.5">
        <div className="grid grid-cols-3 gap-1 bg-background p-1 rounded-xl border border-border text-xs">
          {(
            [
              ['costume', '服装库', Shirt],
              ['pose', '姿势库', PersonStanding],
              ['character', '原创角色卡', Users],
            ] as const
          ).map(([k, lbl, Icon]) => (
            <button
              key={k}
              type="button"
              onClick={() => {
                setKind(k)
                setCategory('')
                setPage(1)
              }}
              className={`cursor-pointer py-1.5 rounded-lg font-medium inline-flex items-center justify-center gap-1 transition-colors ${
                kind === k ? 'bg-foreground text-background' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Icon className="size-3.5" />
              {lbl}
            </button>
          ))}
        </div>

        {/* Search input */}
        <div className="relative">
          <Search className="size-3.5 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setPage(1)
            }}
            placeholder={
              kind === 'costume'
                ? '搜服装：针织 / 百褶裙 / 汉服 / 礼服 / 牛仔...'
                : kind === 'pose'
                  ? '搜姿势：站姿 / 正面 / 可爱 / 扭身 / 坐姿...'
                  : '搜角色卡：日韩 / 国风 / 甜美 / 学院...'
            }
            className="w-full rounded-xl bg-background border border-border pl-8 pr-3 py-1.5 text-xs text-foreground"
          />
        </div>

        {/* Category filter pills */}
        <div className="flex items-center gap-1 overflow-x-auto pb-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => {
              setCategory('')
              setPage(1)
            }}
            className={`cursor-pointer shrink-0 px-2 py-0.5 rounded-md border ${
              !category ? 'bg-muted border-foreground text-foreground font-medium' : 'border-border text-muted-foreground'
            }`}
          >
            全部 ({total})
          </button>
          {categories.slice(0, 12).map((c) => (
            <button
              key={c.name}
              type="button"
              onClick={() => {
                setCategory(c.name)
                setPage(1)
              }}
              className={`cursor-pointer shrink-0 px-2 py-0.5 rounded-md border ${
                category === c.name
                  ? 'bg-muted border-foreground text-foreground font-medium'
                  : 'border-border text-muted-foreground hover:text-foreground'
              }`}
            >
              {c.name}
            </button>
          ))}
        </div>
      </div>

      {/* Grid */}
      <div className="flex-1 overflow-y-auto p-3">
        {loading ? (
          <div className="py-12 flex items-center justify-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            正在检索本地 SFW 视觉参考图库...
          </div>
        ) : items.length === 0 ? (
          <div className="py-12 text-center text-xs text-muted-foreground">未找到匹配素材，请更换关键词</div>
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-2 gap-2">
            {items.map((item) => {
              const isPinned =
                kind === 'costume'
                  ? pinnedCostumes.some((x) => x.id === item.id)
                  : kind === 'pose'
                    ? pinnedPoses.some((x) => x.id === item.id)
                    : false
              return (
                <div
                  key={item.id}
                  className={`rounded-xl border overflow-hidden bg-background flex flex-col transition-all ${
                    isPinned ? 'border-foreground ring-1 ring-foreground/30' : 'border-border hover:border-muted-foreground/60'
                  }`}
                >
                  <div className="relative bg-muted aspect-[3/4] overflow-hidden">
                    <img
                      src={item.thumb_url}
                      alt={item.title}
                      loading="lazy"
                      onClick={() => onPreviewImage(item.img_url, item.title)}
                      className="cursor-pointer w-full h-full object-cover"
                    />
                    {isPinned && (
                      <span className="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded-md bg-foreground text-background text-[10px] font-semibold inline-flex items-center gap-0.5">
                        <Check className="size-2.5" />
                        已选
                      </span>
                    )}
                    <span className="absolute bottom-1 left-1 px-1.5 py-0.5 rounded bg-black/70 text-white text-[10px] truncate max-w-[90%]">
                      {item.category}
                    </span>
                  </div>
                  <div className="p-2 space-y-1.5 flex-1 flex flex-col justify-between">
                    <div className="text-[11px] font-medium leading-snug line-clamp-2" title={item.title}>
                      {item.title}
                    </div>
                    {kind === 'character' ? (
                      <button
                        type="button"
                        disabled={importingId === item.id}
                        onClick={async () => {
                          setImportingId(item.id)
                          try {
                            await onImportCharacter(item)
                          } finally {
                            setImportingId('')
                          }
                        }}
                        className="cursor-pointer w-full py-1 rounded-lg border border-border hover:bg-muted text-[11px] font-medium inline-flex items-center justify-center gap-1"
                      >
                        {importingId === item.id ? <Loader2 className="size-3 animate-spin" /> : <UserPlus className="size-3" />}
                        导入为人模
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => (kind === 'costume' ? onToggleCostume(item) : onTogglePose(item))}
                        className={`cursor-pointer w-full py-1 rounded-lg text-[11px] font-medium border transition-colors ${
                          isPinned
                            ? 'bg-foreground text-background border-foreground'
                            : 'border-border hover:bg-muted text-foreground'
                        }`}
                      >
                        {isPinned ? '取消选中' : kind === 'costume' ? '选为服装参考' : '选为姿势参考'}
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Pagination */}
      <div className="px-3 py-2 border-t border-border bg-card flex items-center justify-between text-xs text-muted-foreground">
        <span>
          共 {total} 项 · 第 {page}/{totalPages} 页
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="cursor-pointer p-1 rounded border border-border disabled:opacity-40 hover:bg-muted"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            className="cursor-pointer p-1 rounded border border-border disabled:opacity-40 hover:bg-muted"
          >
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      </div>
    </div>
  )
}

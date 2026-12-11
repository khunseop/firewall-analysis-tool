import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { CheckCircle2, Loader2, AlertTriangle, XCircle, Info, Activity, Search, X, ChevronRight } from 'lucide-react'
import { getNotifications, type NotificationLog, type NotificationType } from '@/api/notifications'
import { listDevices } from '@/api/devices'
import { cn } from '@/lib/utils'
import { TableSkeleton } from '@/components/shared/Skeleton'
import { EmptyState } from '@/components/shared/EmptyState'
import { queryKeys } from '@/api/queryKeys'
import { PageHeader } from '@/components/shared/PageHeader'
import { getSeenAt, markNotificationsSeen, notificationTime } from '@/lib/notificationSeen'

const TYPE_CONFIG: Record<string, { icon: React.ComponentType<{ className?: string }>; color: string; label: string }> = {
  success: { icon: CheckCircle2,  color: 'text-status-ok',     label: '성공' },
  info:    { icon: Info,          color: 'text-ds-on-surface-muted', label: '정보' },
  warning: { icon: AlertTriangle, color: 'text-status-warn',   label: '경고' },
  error:   { icon: XCircle,       color: 'text-status-danger', label: '오류' },
}

const CATEGORY_LABEL: Record<string, string> = {
  sync:              '동기화',
  schedule:          '스케줄',
  analysis:          '분석',
  deletion_workflow: '삭제 워크플로우',
  device:            '장비',
  user:              '계정',
  auth:              '로그인',
  system:            '시스템',
  change:            '정책 변경',
}

/** 알림을 눌렀을 때 갈 화면 — 그 일을 다시 보거나 이어서 할 수 있는 곳 */
const CATEGORY_TARGET: Record<string, { to: string; label: string }> = {
  sync:              { to: '/devices', label: '장비 화면' },
  change:            { to: '/policy-diff', label: '정책 비교 화면' },
  device:            { to: '/devices', label: '장비 화면' },
  schedule:          { to: '/schedules', label: '스케줄 화면' },
  analysis:          { to: '/analysis', label: '분석 화면' },
  deletion_workflow: { to: '/analysis/projects/deletion_workflow', label: '삭제 워크플로우' },
  user:              { to: '/settings?tab=accounts', label: '계정 관리' },
  auth:              { to: '/settings?tab=accounts', label: '계정 관리' },
}

type TabKey = 'work' | 'sync' | 'analysis' | 'error' | 'account'

// 로그인·계정 기록은 양이 많아 실제 작업 알림을 덮으므로 기본 탭에서 빼고 따로 모은다
const ACCOUNT_CATEGORIES = 'auth,user'
const TABS: { key: TabKey; label: string; filter: { category?: string; exclude_category?: string; type?: NotificationType } }[] = [
  { key: 'work',     label: '작업 알림',   filter: { exclude_category: ACCOUNT_CATEGORIES } },
  { key: 'sync',     label: '동기화',      filter: { category: 'sync,schedule,change' } },
  { key: 'analysis', label: '분석',        filter: { category: 'analysis,deletion_workflow' } },
  { key: 'error',    label: '오류',        filter: { type: 'error' } },
  { key: 'account',  label: '로그인·계정', filter: { category: ACCOUNT_CATEGORIES } },
]

const PAGE_SIZE = 50
const WEEKDAY = ['일', '월', '화', '수', '목', '금', '토']

function dayKey(d: Date) {
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
}

function dayLabel(d: Date) {
  const today = new Date()
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
  const base = `${d.getMonth() + 1}월 ${d.getDate()}일 ${WEEKDAY[d.getDay()]}요일`
  if (dayKey(d) === dayKey(today)) return `오늘 · ${base}`
  if (dayKey(d) === dayKey(yesterday)) return `어제 · ${base}`
  return d.getFullYear() === today.getFullYear() ? base : `${d.getFullYear()}년 ${base}`
}

function timeLabel(d: Date) {
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

/** 예전 기록의 "Device ID 3 …" 머리말을 장비 이름으로 바꿔 읽기 쉽게 한다 */
const DEVICE_ID_PREFIX = /^Device ID (\d+)\s*/

function NotificationRow({ n, isNew, deviceNames }: { n: NotificationLog; isNew: boolean; deviceNames: Map<number, string> }) {
  const typeConf = TYPE_CONFIG[n.type] ?? TYPE_CONFIG.info
  const Icon = typeConf.icon
  const at = new Date(n.timestamp)
  const legacy = n.message.match(DEVICE_ID_PREFIX)
  const deviceName = n.device_name ?? (n.device_id != null ? deviceNames.get(n.device_id) : undefined)
    ?? (legacy ? deviceNames.get(Number(legacy[1])) : undefined)
  const message = n.message.replace(DEVICE_ID_PREFIX, '')
  const showMessage = message && message !== n.title
  const target = n.category ? CATEGORY_TARGET[n.category] : undefined

  const body = (
    <>
      <span className="w-11 shrink-0 text-xs text-ds-on-surface-muted tabular-nums pt-px">{timeLabel(at)}</span>
      <span className="relative shrink-0 pt-0.5" title={typeConf.label}>
        <Icon className={cn('w-3.5 h-3.5', typeConf.color)} aria-hidden="true" />
        <span className="sr-only">{typeConf.label}</span>
      </span>
      <span className="flex-1 min-w-0">
        <span className="flex items-center gap-2">
          <span className={cn('text-13 text-ds-on-surface truncate', isNew ? 'font-semibold' : 'font-medium')}>{n.title}</span>
          {isNew && <span className="shrink-0 text-10 font-semibold text-ds-tertiary bg-ds-tertiary/8 rounded px-1.5 py-px">새 알림</span>}
        </span>
        {showMessage && (
          // 여러 줄 메시지(정책 변경 요약 — 장비별 한 줄)는 줄을 살려 보여 준다
          <span
            className={cn('block text-xs text-ds-on-surface-variant mt-0.5', message.includes('\n') ? 'whitespace-pre-line line-clamp-8' : 'truncate')}
            title={message}
          >
            {message}
          </span>
        )}
      </span>
      <span className="hidden md:flex items-center gap-3 shrink-0 text-xs pt-px">
        {deviceName && <span className="font-mono text-ds-on-surface-variant max-w-[180px] truncate">{deviceName}</span>}
        {n.username && <span className="text-ds-on-surface-muted">{n.username}</span>}
        {n.category && <span className="w-20 text-right text-11 text-ds-on-surface-muted">{CATEGORY_LABEL[n.category] ?? n.category}</span>}
      </span>
      <ChevronRight
        className={cn('w-3.5 h-3.5 shrink-0 mt-0.5 transition-opacity', target ? 'text-ds-on-surface-muted opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100' : 'opacity-0')}
        aria-hidden="true"
      />
    </>
  )

  const rowCls = 'group flex items-start gap-3 px-5 py-2.5 transition-colors'
  return target ? (
    <Link
      to={target.to}
      title={`${target.label}으로 이동`}
      className={cn(rowCls, 'hover:bg-ds-surface-container-low focus-visible:outline-none focus-visible:bg-ds-surface-container-low')}
    >
      {body}
    </Link>
  ) : (
    <div className={rowCls}>{body}</div>
  )
}

export function NotificationsPage() {
  const [activeTab, setActiveTab] = useState<TabKey>('work')
  const [search, setSearch] = useState('')
  const [appliedSearch, setAppliedSearch] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  // 이번에 화면을 열기 전 마지막 확인 시각 — 이후에 생긴 알림을 '새 알림'으로 표시하고, 연 순간 확인한 것으로 기록한다
  const [seenAt] = useState(getSeenAt)
  useEffect(() => { markNotificationsSeen() }, [])

  // 검색어는 입력을 잠깐 멈추면 적용한다(검색 버튼 없이)
  useEffect(() => {
    const t = setTimeout(() => setAppliedSearch(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])

  const tabFilter = TABS.find((t) => t.key === activeTab)?.filter ?? {}

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading } = useInfiniteQuery({
    queryKey: queryKeys.notifications(activeTab, appliedSearch, dateFrom, dateTo),
    queryFn: ({ pageParam = 0 }) =>
      getNotifications({
        skip: pageParam as number,
        limit: PAGE_SIZE,
        ...tabFilter,
        search: appliedSearch || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      }),
    getNextPageParam: (lastPage, pages) => {
      const loaded = pages.reduce((s, p) => s + p.items.length, 0)
      return loaded < lastPage.total ? loaded : undefined
    },
    initialPageParam: 0,
    staleTime: 30_000,
  })

  const { data: devices = [] } = useQuery({ queryKey: queryKeys.devices, queryFn: listDevices, staleTime: 5 * 60_000 })
  const deviceNames = useMemo(() => new Map(devices.map((d) => [d.id, d.name])), [devices])

  const items = useMemo(() => data?.pages.flatMap((p) => p.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? 0

  const days = useMemo(() => {
    const out: { key: string; label: string; items: NotificationLog[] }[] = []
    for (const n of items) {
      const d = new Date(n.timestamp)
      const key = dayKey(d)
      const last = out[out.length - 1]
      if (last?.key === key) last.items.push(n)
      else out.push({ key, label: dayLabel(d), items: [n] })
    }
    return out
  }, [items])

  const newCount = seenAt > 0 ? items.filter((n) => notificationTime(n.timestamp) > seenAt).length : 0
  const hasActiveFilter = !!(appliedSearch || dateFrom || dateTo)
  const resetFilters = () => { setSearch(''); setAppliedSearch(''); setDateFrom(''); setDateTo('') }

  const description = isLoading
    ? undefined
    : [
        `${total.toLocaleString()}건`,
        newCount > 0 ? `지난번 확인 이후 새 알림 ${newCount}건` : '',
      ].filter(Boolean).join(' · ')

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="알림" description={description} />

      <div className="card rounded-xl overflow-clip">
        {/* 탭 + 찾기 */}
        <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b border-ds-outline-variant/8 px-5 pt-2">
          <div role="tablist" aria-label="알림 종류" className="flex items-center">
            {TABS.map((tab) => (
              <button
                key={tab.key}
                role="tab"
                aria-selected={activeTab === tab.key}
                onClick={() => setActiveTab(tab.key)}
                className={cn(
                  'h-9 px-4 text-13 font-semibold tracking-tight transition-colors duration-200 border-b-2 -mb-px',
                  activeTab === tab.key
                    ? 'text-ds-tertiary border-ds-tertiary'
                    : 'text-ds-on-surface-variant border-transparent hover:text-ds-on-surface'
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2 pb-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-ds-on-surface-muted pointer-events-none" aria-hidden="true" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="제목·메시지·장비명"
                aria-label="알림 검색"
                className="w-56 h-8 pl-8 pr-7 text-13 bg-ds-surface-container-low rounded-lg border border-ds-outline-variant/20 focus:outline-none focus:border-ds-tertiary/60 focus:ring-2 focus:ring-ds-tertiary/20 placeholder:text-ds-on-surface-muted"
              />
              {search && (
                <button type="button" onClick={() => setSearch('')} aria-label="검색어 지우기" className="absolute right-2 top-1/2 -translate-y-1/2">
                  <X className="w-3.5 h-3.5 text-ds-on-surface-muted hover:text-ds-on-surface" />
                </button>
              )}
            </div>
            <div className="flex items-center gap-1 text-xs text-ds-on-surface-muted">
              <input
                type="date"
                value={dateFrom}
                max={dateTo || undefined}
                onChange={(e) => setDateFrom(e.target.value)}
                aria-label="시작일"
                className="h-8 px-2 text-xs bg-ds-surface-container-low rounded-lg border border-ds-outline-variant/20 focus:outline-none focus:border-ds-tertiary/60 text-ds-on-surface"
              />
              <span aria-hidden="true">~</span>
              <input
                type="date"
                value={dateTo}
                min={dateFrom || undefined}
                onChange={(e) => setDateTo(e.target.value)}
                aria-label="종료일"
                className="h-8 px-2 text-xs bg-ds-surface-container-low rounded-lg border border-ds-outline-variant/20 focus:outline-none focus:border-ds-tertiary/60 text-ds-on-surface"
              />
            </div>
            {hasActiveFilter && (
              <button type="button" onClick={resetFilters} className="h-8 px-2 text-xs font-medium text-ds-on-surface-variant hover:text-ds-on-surface">
                조건 지우기
              </button>
            )}
          </div>
        </div>

        {isLoading ? (
          <TableSkeleton rows={8} cols={4} />
        ) : items.length === 0 ? (
          hasActiveFilter ? (
            <EmptyState icon={Search} title="조건에 맞는 알림이 없습니다" description="검색어나 기간을 바꿔 보세요." />
          ) : (
            <EmptyState icon={Activity} title="아직 알림이 없습니다" description="동기화나 분석을 실행하면 여기에 기록됩니다." />
          )
        ) : (
          <>
            {days.map((day) => (
              <section key={day.key} aria-label={day.label}>
                <h2 className="sticky top-13 z-[1] px-5 py-1.5 text-11 font-semibold text-ds-on-surface-variant bg-ds-surface-container-low/95 backdrop-blur-sm border-y border-ds-outline-variant/8 first:border-t-0">
                  {day.label}
                  <span className="ml-2 font-normal text-ds-on-surface-muted tabular-nums">{day.items.length}건</span>
                </h2>
                <div className="divide-y divide-ds-outline-variant/8">
                  {day.items.map((n) => (
                    <NotificationRow
                      key={n.id}
                      n={n}
                      isNew={seenAt > 0 && notificationTime(n.timestamp) > seenAt}
                      deviceNames={deviceNames}
                    />
                  ))}
                </div>
              </section>
            ))}

            {hasNextPage && (
              <div className="px-5 py-3 border-t border-ds-outline-variant/8 flex justify-center">
                <button
                  onClick={() => fetchNextPage()}
                  disabled={isFetchingNextPage}
                  className="flex items-center gap-2 text-13 font-semibold text-ds-tertiary hover:underline disabled:opacity-50"
                >
                  {isFetchingNextPage && <Loader2 className="w-4 h-4 animate-spin" />}
                  {isFetchingNextPage ? '불러오는 중…' : `이전 알림 더 보기 (${(total - items.length).toLocaleString()}건 남음)`}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

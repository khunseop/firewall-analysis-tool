import { useEffect, useRef, useState, useCallback } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { useAuthStore } from '@/store/authStore'
import { DeviceSearch } from '@/components/shared/DeviceSearch'
import { cn } from '@/lib/utils'
import { useQuery } from '@tanstack/react-query'
import { getNotifications } from '@/api/notifications'
import { queryKeys } from '@/api/queryKeys'
import { useSeenAt, notificationTime } from '@/lib/notificationSeen'

// 메뉴 라벨은 각 화면의 PageHeader 제목과 같은 말을 쓴다(메뉴 → 화면 제목 매칭).
// 업무 흐름에 따라 조회 | 분석 | 운영으로 묶고, 그룹 사이에 구분선을 둔다.
const NAV_GROUPS: { to: string; label: string; end?: boolean }[][] = [
  [{ to: '/', label: '대시보드', end: true }],
  [
    { to: '/devices', label: '장비' },
    { to: '/policies', label: '정책' },
    { to: '/objects', label: '객체' },
  ],
  [
    { to: '/analysis', label: '분석' },
    { to: '/policy-diff', label: '정책 비교' },
  ],
  [{ to: '/schedules', label: '스케줄' }],
]

/** 알림 메뉴 — 마지막으로 알림 화면을 본 뒤 새 작업 알림이 생겼으면 점으로 알린다 */
function NotificationsLink() {
  const seenAt = useSeenAt()
  const { data } = useQuery({
    queryKey: queryKeys.notificationsLatest,
    queryFn: () => getNotifications({ limit: 1, exclude_category: 'auth,user' }),
    refetchInterval: 60_000,
    staleTime: 30_000,
  })
  const latest = data?.items[0]
  const hasNew = !!latest && notificationTime(latest.timestamp) > seenAt
  return (
    <NavLink to="/notifications" className={(p) => cn(utilLinkClass(p), 'relative')} aria-label={hasNew ? '알림 (새 알림 있음)' : undefined}>
      알림
      {hasNew && <span className="absolute top-1 right-1.5 w-1.5 h-1.5 rounded-full bg-ds-error" aria-hidden="true" />}
    </NavLink>
  )
}

const FOCUS_RING = 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary focus-visible:ring-inset'

const utilLinkClass = ({ isActive }: { isActive: boolean }) =>
  cn(
    'px-3 py-1.5 text-xs font-medium rounded-lg transition-colors',
    FOCUS_RING,
    isActive ? 'text-ds-tertiary bg-ds-tertiary/8' : 'text-ds-on-surface-variant hover:bg-black/5 hover:text-ds-on-surface'
  )

export function Navbar() {
  const logout = useAuthStore((s) => s.logout)
  const navigate = useNavigate()
  const navRef = useRef<HTMLElement>(null)
  const [canScrollLeft, setCanScrollLeft] = useState(false)
  const [canScrollRight, setCanScrollRight] = useState(false)

  const updateScrollHints = useCallback(() => {
    const el = navRef.current
    if (!el) return
    setCanScrollLeft(el.scrollLeft > 0)
    setCanScrollRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 1)
  }, [])

  useEffect(() => {
    const el = navRef.current
    if (!el) return
    updateScrollHints()
    const resizeObserver = new ResizeObserver(updateScrollHints)
    resizeObserver.observe(el)
    el.addEventListener('scroll', updateScrollHints, { passive: true })
    return () => {
      resizeObserver.disconnect()
      el.removeEventListener('scroll', updateScrollHints)
    }
  }, [updateScrollHints])

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <header className="h-full w-full flex items-center px-4 md:px-6 gap-6 bg-white shadow-navbar">
      {/* Logo */}
      <span className="text-[15px] font-extrabold tracking-tight text-ds-tertiary font-headline shrink-0">
        FAT
      </span>

      {/* Nav */}
      <div className="relative flex-1 min-w-0 h-full">
        <nav ref={navRef} className="nav-scroll flex items-center overflow-x-auto min-w-0 h-full">
          {NAV_GROUPS.map((group, gi) => (
            <div key={gi} className="flex items-center h-full">
              {gi > 0 && <span aria-hidden className="w-px h-3.5 bg-ds-outline-variant/40 mx-1.5 shrink-0" />}
              {group.map(({ to, label, end }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  className={({ isActive }) =>
                    cn(
                      'relative flex items-center h-full px-3 text-13 font-medium whitespace-nowrap transition-colors',
                      'after:absolute after:bottom-0 after:left-3 after:right-3 after:h-[2px] after:rounded-full after:transition-all',
                      FOCUS_RING,
                      isActive
                        ? 'text-ds-tertiary font-semibold after:bg-ds-tertiary'
                        : 'text-ds-on-surface-variant hover:text-ds-on-surface after:bg-transparent'
                    )
                  }
                >
                  {label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        {/* 스크롤 가능함을 알리는 좌우 페이드 힌트 */}
        <div
          aria-hidden
          className={cn(
            'pointer-events-none absolute inset-y-0 left-0 w-6 bg-gradient-to-r from-white to-transparent transition-opacity',
            canScrollLeft ? 'opacity-100' : 'opacity-0'
          )}
        />
        <div
          aria-hidden
          className={cn(
            'pointer-events-none absolute inset-y-0 right-0 w-6 bg-gradient-to-l from-white to-transparent transition-opacity',
            canScrollRight ? 'opacity-100' : 'opacity-0'
          )}
        />
      </div>

      {/* Right */}
      <div className="flex items-center gap-0.5 shrink-0">
        <DeviceSearch />

        <div className="w-px h-4 bg-ds-outline-variant/20 mx-2" />

        <NavLink to="/docs" className={utilLinkClass}>가이드</NavLink>
        <NotificationsLink />
        <NavLink to="/settings" className={utilLinkClass}>설정</NavLink>

        <div className="w-px h-4 bg-ds-outline-variant/20 mx-2" />

        <button
          onClick={handleLogout}
          className={cn('px-3 py-1.5 text-xs font-medium rounded-lg transition-colors text-ds-on-surface-muted hover:bg-ds-error/8 hover:text-ds-error', FOCUS_RING)}
        >
          로그아웃
        </button>
      </div>
    </header>
  )
}

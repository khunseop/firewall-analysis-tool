import { useSyncExternalStore } from 'react'

/**
 * 알림을 마지막으로 확인한 시각(브라우저별) — 서버에 읽음 상태를 두지 않고도
 * "지난번 확인 이후 새로 생긴 알림"을 표시하기 위함.
 */
const KEY = 'fat-notifications-seen-at'
const EVENT = 'fat-notifications-seen'

export function getSeenAt(): number {
  const v = Number(localStorage.getItem(KEY))
  return Number.isFinite(v) ? v : 0
}

export function markNotificationsSeen(at = Date.now()) {
  localStorage.setItem(KEY, String(at))
  window.dispatchEvent(new Event(EVENT))
}

function subscribe(cb: () => void) {
  window.addEventListener(EVENT, cb)
  window.addEventListener('storage', cb)
  return () => {
    window.removeEventListener(EVENT, cb)
    window.removeEventListener('storage', cb)
  }
}

export function useSeenAt(): number {
  return useSyncExternalStore(subscribe, getSeenAt)
}

/** 알림 기록의 시각 문자열(서버가 시간대 없이 보냄)을 ms로 */
export function notificationTime(ts: string): number {
  return new Date(ts).getTime()
}

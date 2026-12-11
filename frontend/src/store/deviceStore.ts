import { useCallback, useState } from 'react'
import { create } from 'zustand'
import { persist } from 'zustand/middleware'

interface DeviceStore {
  /** 여러 대 선택 화면(정책·객체)이 함께 쓰는 선택 목록 */
  selectedIds: number[]
  /** 마지막으로 다룬 장비 — 한 대만 고르는 화면(정책 비교·추이·프로젝트 등)의 시작값 */
  focusId: number | null
  setSelectedIds: (ids: number[]) => void
  toggleId: (id: number) => void
  clearSelection: () => void
  selectAll: (allIds: number[]) => void
  /** 한 대 선택 화면에서 장비를 골랐을 때 — 여러 대 선택이 비어 있으면 그 장비로 채운다 */
  focusDevice: (id: number | null) => void
}

export const useDeviceStore = create<DeviceStore>()(
  persist(
    (set, get) => ({
      selectedIds: [],
      focusId: null,
      setSelectedIds: (ids) => {
        const { focusId } = get()
        set({ selectedIds: ids, focusId: focusId != null && ids.includes(focusId) ? focusId : (ids[0] ?? focusId) })
      },
      toggleId: (id) => {
        const cur = get().selectedIds
        if (cur.includes(id)) {
          const next = cur.filter((x) => x !== id)
          set({ selectedIds: next, focusId: get().focusId === id ? (next[0] ?? id) : get().focusId })
        } else {
          set({ selectedIds: [...cur, id], focusId: id })
        }
      },
      clearSelection: () => set({ selectedIds: [] }),
      selectAll: (allIds) => set({ selectedIds: allIds }),
      focusDevice: (id) => {
        if (id == null) return
        set({ focusId: id, ...(get().selectedIds.length === 0 ? { selectedIds: [id] } : {}) })
      },
    }),
    { name: 'fat-device-selection' }
  )
)

/** 한 대 선택 화면의 시작 장비 — 마지막으로 다룬 장비, 없으면 여러 대 선택의 첫 장비 */
export function initialFocusDevice(): number | null {
  const { focusId, selectedIds } = useDeviceStore.getState()
  return focusId ?? selectedIds[0] ?? null
}

/** 한 대 선택 화면용 — 마지막으로 다룬 장비로 시작하고, 고르면 그 장비를 기억한다 */
export function useFocusedDevice() {
  const [id, setId] = useState<number | null>(initialFocusDevice)
  const focusDevice = useDeviceStore((s) => s.focusDevice)
  const set = useCallback((next: number | null) => { setId(next); focusDevice(next) }, [focusDevice])
  return [id, set] as const
}

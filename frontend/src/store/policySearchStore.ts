import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { PolicySearchRequest } from '@/api/firewall'
import { buildRequestFromFilterTree, migrateLegacyTree, type FilterTree } from '@/components/shared/queryBuilderModel'

/**
 * 정책 검색 화면의 "조건" 상태만 보관합니다.
 * 검색 결과(policies 등 대용량)는 React Query 캐시가 단일 소스입니다 —
 * 마지막 실행 조건(searchRequest)을 persist해 두면 새로고침 시 쿼리가 자동 재실행됩니다.
 */
interface PolicySearchStore {
  filterTree: FilterTree
  filtersOpen: boolean
  quickFilterText: string
  // 마지막으로 실행한 검색 요청 (null이면 아직 검색 전)
  searchRequest: PolicySearchRequest | null

  setFilterTree: (tree: FilterTree) => void
  setFiltersOpen: (v: boolean) => void
  setQuickFilterText: (text: string) => void
  setSearchRequest: (req: PolicySearchRequest | null) => void
  reset: () => void
}

const INITIAL = {
  filterTree: [] as FilterTree,
  filtersOpen: false,
  quickFilterText: '',
  searchRequest: null as PolicySearchRequest | null,
}

export const usePolicySearchStore = create<PolicySearchStore>()(
  persist(
    (set) => ({
      ...INITIAL,
      setFilterTree: (filterTree) => set({ filterTree }),
      setFiltersOpen: (filtersOpen) => set({ filtersOpen }),
      setQuickFilterText: (quickFilterText) => set({ quickFilterText }),
      setSearchRequest: (searchRequest) => set({ searchRequest }),
      reset: () => set(INITIAL),
    }),
    {
      name: 'fat-policy-search',
      // v1: 연산자 통일(제외 토글·겹침·그룹 내 단일 연결). 이전에 저장된 조건은 같은 결과가 나오도록 변환하고,
      // 마지막 검색 요청도 변환된 조건으로 다시 만든다(새로고침 시 자동 재검색).
      version: 1,
      migrate: (persisted, version) => {
        const state = (persisted ?? {}) as Partial<PolicySearchStore>
        if (version >= 1) return state as PolicySearchStore
        const filterTree = migrateLegacyTree(state.filterTree)
        const deviceIds = state.searchRequest?.device_ids
        return {
          ...INITIAL,
          ...state,
          filterTree,
          searchRequest: deviceIds ? (buildRequestFromFilterTree(filterTree, deviceIds) as unknown as PolicySearchRequest) : null,
        } as PolicySearchStore
      },
    }
  )
)

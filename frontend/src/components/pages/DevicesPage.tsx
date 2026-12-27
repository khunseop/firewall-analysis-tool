import { useState, useMemo, useCallback, useRef, useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Upload, Download, RefreshCw, Search, XCircle, CheckCircle2, AlertCircle, Loader2, FileDown, X } from 'lucide-react'
import type { IRowNode, FilterChangedEvent } from '@ag-grid-community/core'
import { AgGridWrapper, type AgGridWrapperHandle } from '@/components/shared/AgGridWrapper'
import { rowIdFromId } from '@/lib/utils'
import { Input } from '@/components/ui/input'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import { useConfirm } from '@/components/shared/ConfirmDialog'
import { listDevices, createDevice, updateDevice, deleteDevice, testConnection, syncAll, downloadDeviceTemplate, bulkImportDevices, getActiveExportTasks, downloadExportResult, cancelExportTask, deleteExportTask, type Device, type DeviceCreate, type DeviceUpdate, type DirectExportType } from '@/api/devices'
import { useSyncStatusWebSocket, type SyncWebSocketMessage } from '@/hooks/useWebSocket'
import { notify } from '@/lib/notify'
import { errorMessage } from '@/lib/errorMessage'
import { createNotification } from '@/api/notifications'
import { DeviceDetailDialog } from './devices/DeviceDetailDialog'
import { queryKeys } from '@/api/queryKeys'
import { DeviceFormDialog } from './devices/DeviceFormDialog'
import { BulkOptionsDialog } from './devices/BulkOptionsDialog'
import { BulkGroupDialog } from './devices/BulkGroupDialog'
import { DirectExportDialog } from './devices/DirectExportDialog'
import { buildColumnDefs } from './devices/deviceColumns'
import { BulkResultDialog } from './devices/BulkResultDialog'
import { useBulkRun } from './devices/useBulkRun'
import { DeviceStatusStrip, type DeviceStatusFilter } from './devices/DeviceStatusStrip'
import { DeviceSelectionActions } from './devices/DeviceSelectionActions'
import { ColumnChooser } from './devices/ColumnChooser'
import { DEFAULT_HIDDEN_COLUMNS, toSshHitCommandChoice, fromSshHitCommandChoice } from './devices/constants'
import { ActionMenu } from '@/components/shared/ActionMenu'
import { useDeviceSearchStore } from '@/store/deviceSearchStore'
import { PageHeader } from '@/components/shared/PageHeader'
import { Button } from '@/components/ui/button'
import { SystemImportDialog } from './devices/SystemImportDialog'
import { STATUS_COLOR } from '@/lib/statusColors'

// 완료 작업은 하루 동안 목록에 남으므로, 오늘이 아니면 날짜도 함께 보여 준다
function formatExportTime(iso: string): string {
  const d = new Date(iso)
  const time = d.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })
  return d.toDateString() === new Date().toDateString() ? time : `${d.getMonth() + 1}/${d.getDate()} ${time}`
}

interface ExportTaskInfo {
  // WebSocket 메시지가 onTasksStarted 등록보다 먼저 도착하면 종류를 알 수 없어 null일 수 있음
  exportType: DirectExportType | null
  deviceIds: number[]
  createdAt: string | null
  status: 'pending' | 'in_progress' | 'success' | 'failure'
  step: string | null
  progressCurrent: number
  progressTotal: number
  errorMessage?: string | null
  resultFilename?: string | null
  // 다른 사용자가 요청한 결과도 받을 수 있으므로 누가 요청했는지 표시 (서버 목록에서 복구한 작업만 알 수 있음)
  requestedBy?: string | null
}

// 그리드 옵션은 모듈 상수로 — 렌더마다 새 객체·함수를 넘기면 AG Grid가 컬럼 정의를 다시 만들고(defaultColDef)
// 선택 상태를 재계산(rowSelection)하며, 행 스타일을 다시 적용(getRowStyle)한다. 동기화 중에는 WebSocket 메시지마다 렌더된다.
const DEVICE_GRID_ROW_SELECTION = { mode: 'multiRow', checkboxes: true, headerCheckbox: true, selectAll: 'filtered' } as const
const DEVICE_GRID_DEFAULT_COL_DEF = { resizable: true, sortable: true }
// 한쪽 테두리 대신 행 전체 틴트 — 셀 내용이 밀리지 않고, 상태 컬럼의 '실패' 글자가 의미를 전달한다
const deviceRowStyle = (p: { data?: Device }) => {
  const s = p.data?.last_sync_status
  return s === 'failure' || s === 'error' ? { backgroundColor: STATUS_COLOR.dangerBg } : undefined
}

const EXPORT_TYPE_LABEL: Record<DirectExportType, string> = { policies: '정책', objects: '객체', hit_dates: '사용이력' }
const exportTypeLabel = (type: DirectExportType | null) => type ? EXPORT_TYPE_LABEL[type] : '작업'

export function DevicesPage() {
  const queryClient = useQueryClient()
  const gridRef = useRef<AgGridWrapperHandle>(null)
  const { quickFilter, setQuickFilter } = useDeviceSearchStore()
  const [groupFilter, setGroupFilter] = useState<string | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [editTarget, setEditTarget] = useState<Device | null>(null)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [bulkFile, setBulkFile] = useState<File | null>(null)
  const [selectedDevices, setSelectedDevices] = useState<Device[]>([])
  const [bulkOptionsOpen, setBulkOptionsOpen] = useState(false)
  const [bulkGroupOpen, setBulkGroupOpen] = useState(false)
  const [directExportOpen, setDirectExportOpen] = useState(false)
  const [detailTarget, setDetailTarget] = useState<Device | null>(null)
  const [systemImportOpen, setSystemImportOpen] = useState(false)
  const [exportTasks, setExportTasks] = useState<Record<number, ExportTaskInfo>>({})
  const [statusFilter, setStatusFilter] = useState<DeviceStatusFilter | null>(null)
  // 폼은 열 때마다 새로 마운트해(키 변경) 이전 입력이 남지 않게 한다.
  const [formSession, setFormSession] = useState(0)
  const [hiddenColumns, setHiddenColumns] = useState<Set<string>>(() => {
    try {
      const saved = localStorage.getItem('fat_device_hidden_columns')
      return new Set<string>(saved ? JSON.parse(saved) : DEFAULT_HIDDEN_COLUMNS)
    } catch { return new Set(DEFAULT_HIDDEN_COLUMNS) }
  })
  const { confirm, ConfirmDialogElement } = useConfirm()
  const { bulkState, runBulk, closeBulk } = useBulkRun()

  const columnDefs = useMemo(() => buildColumnDefs(setDetailTarget, hiddenColumns), [hiddenColumns])

  const toggleColumn = useCallback((id: string, visible: boolean) => {
    setHiddenColumns((prev) => {
      const next = new Set(prev)
      if (visible) next.delete(id); else next.add(id)
      try { localStorage.setItem('fat_device_hidden_columns', JSON.stringify([...next])) } catch { /* 저장 실패는 무시 */ }
      return next
    })
  }, [])

  const openForm = useCallback((device: Device | null) => {
    setEditTarget(device)
    setFormSession((n) => n + 1)
    setFormOpen(true)
  }, [])

  const { data: devices = [], isLoading } = useQuery({ queryKey: queryKeys.devices, queryFn: listDevices })

  // 통합 검색("/")에서 "상세정보"를 고르면 해당 장비의 상세 창을 바로 연다. 장비 목록이 로드된 뒤에 판단한다.
  const location = useLocation()
  const navigate = useNavigate()
  useEffect(() => {
    const openDetailDeviceId = (location.state as { openDetailDeviceId?: number } | null)?.openDetailDeviceId
    if (openDetailDeviceId == null || devices.length === 0) return
    const target = devices.find((d) => d.id === openDetailDeviceId)
    if (target) setDetailTarget(target)
    navigate(location.pathname, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state, devices])

  // devices 쿼리가 갱신될 때 그리드에서 최신 선택 행 데이터를 재동기화
  useEffect(() => {
    const api = gridRef.current?.gridApi
    if (!api) return
    const fresh = api.getSelectedRows() as Device[]
    // Ag-Grid는 외부 시스템이므로 effect 동기화가 적절 (렌더 파생으로 대체 불가)
    // 선택했던 장비가 목록에서 사라져 0건이 된 경우도 반영해야 하므로 빈 배열도 그대로 반영한다.
    setSelectedDevices(fresh)
  }, [devices])

  const existingGroups = useMemo(() =>
    [...new Set(devices.map(d => d.group).filter(Boolean) as string[])].sort()
  , [devices])

  const hasUngrouped = useMemo(() => devices.some(d => d.group == null), [devices])

  const groupCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const d of devices) {
      const key = d.group ?? '__ungrouped__'
      counts[key] = (counts[key] ?? 0) + 1
    }
    return counts
  }, [devices])

  useEffect(() => {
    gridRef.current?.gridApi?.onFilterChanged()
  }, [groupFilter, statusFilter])

  // 필터로 가려진 행은 선택에서 뺀다 — 안 보이는 장비가 선택된 채 남아 일괄 작업 대상에 섞이고,
  // 헤더 체크박스(보이는 행 기준)와 "N개 선택" 숫자가 어긋나는 문제를 막는다.
  const handleFilterChanged = useCallback((e: FilterChangedEvent<Device>) => {
    const visible = new Set<IRowNode<Device>>()
    e.api.forEachNodeAfterFilter((n) => visible.add(n))
    const hidden = e.api.getSelectedNodes().filter((n) => !visible.has(n))
    if (hidden.length > 0) e.api.setNodesSelected({ nodes: hidden, newValue: false })
  }, [])

  const clearSelection = useCallback(() => gridRef.current?.gridApi?.deselectAll(), [])

  const isExternalFilterPresent = useCallback(() => groupFilter !== null || statusFilter !== null, [groupFilter, statusFilter])
  const doesExternalFilterPass = useCallback((node: IRowNode<Device>) => {
    if (groupFilter === '__ungrouped__' && node.data?.group != null) return false
    if (groupFilter !== null && groupFilter !== '__ungrouped__' && node.data?.group !== groupFilter) return false
    const st = node.data?.last_sync_status
    if (statusFilter === 'success') return st === 'success'
    if (statusFilter === 'syncing') return st === 'in_progress' || st === 'pending'
    if (statusFilter === 'error') return st === 'failure' || st === 'error'
    return true
  }, [groupFilter, statusFilter])

  const syncCounts = useMemo(() => ({
    total:   devices.length,
    synced:  devices.filter(d => d.last_sync_status === 'success').length,
    syncing: devices.filter(d => d.last_sync_status === 'in_progress' || d.last_sync_status === 'pending').length,
    error:   devices.filter(d => d.last_sync_status === 'failure' || d.last_sync_status === 'error').length,
  }), [devices])

  const createMutation = useMutation({
    mutationFn: (data: DeviceCreate) => createDevice(data),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: queryKeys.devices }); setFormOpen(false); toast.success('장비가 추가되었습니다.') },
    onError: (e: Error) => toast.error(e.message),
  })
  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: DeviceUpdate }) => updateDevice(id, data),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: queryKeys.devices }); setFormOpen(false); setEditTarget(null); toast.success('장비가 수정되었습니다.') },
    onError: (e: Error) => toast.error(e.message),
  })
  const cancelExportMutation = useMutation({
    mutationFn: (taskId: number) => cancelExportTask(taskId),
    onError: (e: Error) => toast.error(e.message),
  })

  const handleSyncMessage = useCallback((msg: Extract<SyncWebSocketMessage, { type: 'device_sync_status' }>) => {
    const api = gridRef.current?.gridApi ?? null
    let deviceName: string | undefined
    if (api) {
      const node = api.getRowNode(String(msg.device_id))
      if (node?.data) {
        deviceName = node.data.name
        node.setData({
          ...node.data,
          last_sync_status: msg.status,
          last_sync_step: msg.step,
          last_sync_at: (msg.status === 'success' || msg.status === 'failure')
            ? new Date().toISOString()
            : node.data.last_sync_at,
        })
      }
    }
    if (msg.status === 'success') {
      notify('동기화 완료', deviceName ?? `장비 ID ${msg.device_id}`, 'success', { category: 'sync', device_id: msg.device_id, device_name: deviceName })
      queryClient.invalidateQueries({ queryKey: queryKeys.devices })
    } else if (msg.status === 'failure') {
      notify('동기화 실패', deviceName ?? `장비 ID ${msg.device_id}`, 'error', { category: 'sync', device_id: msg.device_id, device_name: deviceName })
      queryClient.invalidateQueries({ queryKey: queryKeys.devices })
    }
  }, [queryClient])

  const handleExportTaskMessage = useCallback((msg: Extract<SyncWebSocketMessage, { type: 'export_task_status' }>) => {
    // 등록 전에 상태 메시지가 먼저 도착해도(경합) 무시하지 않고 항목을 만들어 패널에 표시 —
    // 과거에는 등록 전 도착한 실패 메시지가 조용히 버려져 진행중 스피너가 영원히 멈춰있는 문제가 있었음
    const existing = exportTasks[msg.task_id]
    setExportTasks((prev) => ({
      ...prev,
      [msg.task_id]: {
        exportType: prev[msg.task_id]?.exportType ?? null,
        deviceIds: prev[msg.task_id]?.deviceIds ?? [],
        createdAt: prev[msg.task_id]?.createdAt ?? null,
        status: msg.status,
        step: msg.step,
        progressCurrent: msg.progress_current,
        progressTotal: msg.progress_total,
        errorMessage: msg.error,
        resultFilename: msg.result_filename,
        requestedBy: prev[msg.task_id]?.requestedBy ?? null,
      },
    }))

    if (msg.status === 'success') {
      const label = exportTypeLabel(existing?.exportType ?? null)
      const downloadName = msg.result_filename ?? `${label}_${msg.task_id}.xlsx`
      const action = { label: '다운로드', onClick: () => downloadExportResult(msg.task_id, downloadName) }
      if (msg.error) {
        // 일부만 수집된 경우: 성공 처리하되 경고를 함께 표시 (결과 파일의 '수집 경고' 시트에도 기록됨)
        toast.warning(`직접 추출 일부 완료: ${msg.error}`, { action })
        createNotification({ title: '직접 추출 일부 완료', message: `${label}: ${msg.error}`, type: 'warning', category: 'system' }).catch(console.error)
      } else {
        toast.success(`직접 추출 완료: ${label} 추출이 완료되었습니다.`, { action })
        createNotification({ title: '직접 추출 완료', message: `${label} 추출이 완료되었습니다.`, type: 'success', category: 'system' }).catch(console.error)
      }
    } else if (msg.status === 'failure') {
      const label = exportTypeLabel(existing?.exportType ?? null)
      const errorMessage = msg.error ?? `${label} 추출 중 오류가 발생했습니다.`
      toast.error(`직접 추출 실패: ${errorMessage}`)
      createNotification({ title: '직접 추출 실패', message: errorMessage, type: 'error', category: 'system' }).catch(console.error)
    }
  }, [exportTasks])

  const handleWebSocketMessage = useCallback((msg: SyncWebSocketMessage) => {
    if (msg.type === 'device_sync_status') handleSyncMessage(msg)
    else handleExportTaskMessage(msg)
  }, [handleSyncMessage, handleExportTaskMessage])

  useSyncStatusWebSocket(handleWebSocketMessage)

  // 새로고침 시 진행 중이던 직접 추출 작업 상태 복구
  useEffect(() => {
    getActiveExportTasks().then((tasks) => {
      if (tasks.length === 0) return
      setExportTasks((prev) => {
        const next = { ...prev }
        for (const t of tasks) {
          next[t.id] = {
            exportType: t.export_type,
            deviceIds: t.device_ids,
            createdAt: t.created_at,
            status: t.status,
            step: t.step,
            progressCurrent: t.progress_current,
            progressTotal: t.progress_total,
            errorMessage: t.error_message,
            resultFilename: t.result_filename,
            requestedBy: t.requested_by_username,
          }
        }
        return next
      })
    }).catch(() => { /* 조회 실패는 조용히 무시 (진행상태 복구는 부가 기능) */ })
  }, [])

  const handleExportTasksStarted = useCallback((taskIds: number[], exportType: DirectExportType, deviceIds: number[]) => {
    setExportTasks((prev) => {
      const next = { ...prev }
      for (const taskId of taskIds) {
        next[taskId] = {
          exportType, deviceIds, createdAt: new Date().toISOString(),
          status: 'pending', step: null, progressCurrent: 0, progressTotal: 1,
        }
      }
      return next
    })
  }, [])

  // 진행 중/완료/실패 작업을 모두 보여줌 — 완료 후에는 사용자가 직접 닫기 전까지 다운로드 버튼이 패널에 남아있음
  // (토스트만으로는 몇 초 뒤 자동으로 사라져 다운로드 기회를 놓치는 문제가 있었음)
  const deviceLabelFor = useCallback((deviceIds: number[]) => {
    if (deviceIds.length === 0) return ''
    if (deviceIds.length === 1) {
      return devices.find((d) => d.id === deviceIds[0])?.name ?? `장비#${deviceIds[0]}`
    }
    return `${deviceIds.length}개 장비 통합`
  }, [devices])

  const visibleExportTasks = useMemo(
    () => Object.entries(exportTasks)
      .map(([id, t]) => ({
        id: Number(id), ...t,
        deviceLabel: deviceLabelFor(t.deviceIds),
        timeLabel: t.createdAt ? formatExportTime(t.createdAt) : null,
      }))
      .sort((a, b) => b.id - a.id),
    [exportTasks, deviceLabelFor]
  )

  // X: 확인 후 서버에서 작업 기록과 결과 파일을 지운다 (화면에서만 숨기면 새로고침 시 다시 나타남)
  const handleDeleteExportTask = useCallback(async (taskId: number, label: string) => {
    const ok = await confirm({
      title: '추출 결과를 삭제할까요?',
      description: `${label} 결과 파일과 기록을 지웁니다. 다른 사용자도 더 이상 받을 수 없고 복구할 수 없습니다.`,
      variant: 'destructive',
      confirmLabel: '삭제',
    })
    if (!ok) return
    try {
      await deleteExportTask(taskId)
    } catch (e) {
      const status = (e as { response?: { status?: number } })?.response?.status
      if (status !== 404) {  // 이미 지워졌으면 화면에서만 정리
        toast.error(errorMessage(e, '추출 결과를 삭제하지 못했습니다.'))
        return
      }
    }
    setExportTasks((prev) => {
      const next = { ...prev }
      delete next[taskId]
      return next
    })
    toast.success('추출 결과를 삭제했습니다.')
  }, [confirm])

  const bulkImportMutation = useMutation({
    mutationFn: (file: File) => bulkImportDevices(file),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.devices }); setBulkOpen(false); setBulkFile(null)
      toast.success(`등록 완료: ${result.success_count}/${result.total}개 성공`)
      if (result.failed_count > 0) toast.warning(`실패: ${result.failed_devices.join(', ')}`)
    },
    onError: (e: Error) => toast.error(e.message),
  })

  // 확인 문구에 장비 이름을 전부 나열하면 수십 대일 때 읽을 수 없으므로 앞 5대만 보이고 나머지는 "외 N대"로 줄인다.
  const namePreview = (list: Device[]) => {
    const head = list.slice(0, 5).map((d) => d.name).join(', ')
    return list.length > 5 ? `${head} 외 ${list.length - 5}대` : head
  }

  const handleBulkDelete = useCallback(async () => {
    if (selectedDevices.length === 0) return
    const targets = selectedDevices
    const ok = await confirm({
      title: `장비 ${targets.length}대를 삭제할까요?`,
      description: `${namePreview(targets)}. 각 장비에 수집된 정책·객체·서비스, 분석 결과, 변경 이력, 알림 기록이 함께 삭제되며 복구할 수 없습니다.`,
      variant: 'destructive',
      confirmLabel: `${targets.length}대 삭제`,
    })
    if (!ok) return
    await runBulk('장비 삭제 결과', targets, async (d) => { await deleteDevice(d.id); return '삭제됨' }, {
      onSettled: () => { queryClient.invalidateQueries({ queryKey: queryKeys.devices }); gridRef.current?.gridApi?.deselectAll(); setSelectedDevices([]) },
      onAllOk: () => toast.success(`장비 ${targets.length}대를 삭제했습니다.`),
    })
  }, [selectedDevices, confirm, runBulk, queryClient])

  const handleBulkSync = useCallback(async () => {
    if (selectedDevices.length === 0) return
    const targets = selectedDevices
    const ok = await confirm({
      title: `장비 ${targets.length}대에 동기화를 요청할까요?`,
      description: `${namePreview(targets)}. 장비에 접속해 정책과 객체를 새로 수집합니다. 진행 상황은 목록의 상태 컬럼에서 확인할 수 있습니다.`,
      confirmLabel: '동기화 요청',
    })
    if (!ok) return
    await runBulk('동기화 요청 결과', targets, async (d) => { await syncAll(d.id); return '요청됨 — 진행 상황은 목록의 상태에서 확인하세요.' })
  }, [selectedDevices, confirm, runBulk])

  const handleBulkTestConnection = useCallback(async () => {
    if (selectedDevices.length === 0) return
    await runBulk('연결 테스트 결과', selectedDevices, async (d) => (await testConnection(d.id)).message)
  }, [selectedDevices, runBulk])

  const handleBulkSetOptions = useCallback(async (opts: Pick<DeviceUpdate, 'collect_last_hit_date' | 'use_ssh_for_last_hit_date' | 'ssh_hit_command_mode'>) => {
    setBulkOptionsOpen(false)
    try {
      await Promise.all(selectedDevices.map(d => updateDevice(d.id, opts)))
      queryClient.invalidateQueries({ queryKey: queryKeys.devices })
      toast.success(`${selectedDevices.length}개 장비 수집 옵션이 변경되었습니다.`)
    } catch (e: unknown) { toast.error((e as Error).message) }
  }, [selectedDevices, queryClient])

  const handleBulkSetGroup = useCallback(async (group: string) => {
    setBulkGroupOpen(false)
    try {
      await Promise.all(selectedDevices.map(d => updateDevice(d.id, { group })))
      queryClient.invalidateQueries({ queryKey: queryKeys.devices })
      toast.success(`${selectedDevices.length}개 장비 그룹이 변경되었습니다.`)
    } catch (e: unknown) { toast.error((e as Error).message) }
  }, [selectedDevices, queryClient])

  const handleEdit = useCallback(() => {
    if (selectedDevices.length !== 1) return
    openForm(selectedDevices[0])
  }, [selectedDevices, openForm])

  const sel = selectedDevices.length
  const isSingle = sel === 1
  const addItems = [
    { key: 'new', label: '직접 입력', icon: <Plus className="w-3.5 h-3.5 text-ds-on-surface-variant" />, onSelect: () => openForm(null) },
    { key: 'bulk', label: 'Excel로 일괄 등록', icon: <Upload className="w-3.5 h-3.5 text-ds-on-surface-variant" />, onSelect: () => setBulkOpen(true) },
    { key: 'template', label: '템플릿 다운로드', icon: <Download className="w-3.5 h-3.5 text-ds-on-surface-variant" />, onSelect: () => downloadDeviceTemplate() },
  ]

  return (
    <div className="flex flex-col gap-6">
      {ConfirmDialogElement}
      {systemImportOpen && <SystemImportDialog onClose={() => setSystemImportOpen(false)} />}

      <PageHeader docSlug="devices"
        title="장비"
        actions={
          <>
            <Button
              variant="subtle"
              onClick={() => queryClient.invalidateQueries({ queryKey: queryKeys.devices })}
            >
              <RefreshCw className="!w-3.5 !h-3.5" />
              갱신
            </Button>
            <Button
              variant="subtle"
              onClick={() => setSystemImportOpen(true)}
            >
              <Download className="!w-3.5 !h-3.5" />
              시스템 현황 가져오기
            </Button>
            <ActionMenu
              label="장비 등록"
              variant="gradient"
              icon={<Plus className="!w-3.5 !h-3.5" />}
              className="font-semibold"
              items={addItems}
            />
          </>
        }
      />

      <DeviceStatusStrip counts={syncCounts} active={statusFilter} onChange={setStatusFilter} loading={isLoading} />

      {/* 직접 추출 진행/완료 상태 — 완료·실패 건은 사용자가 닫기(X) 전까지 유지됨 */}
      {visibleExportTasks.length > 0 && (
        <div className="shrink-0 card rounded-xl px-4 py-2.5 flex flex-col gap-2">
          {visibleExportTasks.map((t) => {
            if (t.status === 'success') {
              const label = exportTypeLabel(t.exportType)
              const downloadName = t.resultFilename ?? `${label}_${t.id}.xlsx`
              return (
                <div key={t.id} className="flex items-center gap-2">
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0 text-status-ok" />
                  <span className="text-11 text-ds-on-surface-variant flex-1 truncate">
                    {t.deviceLabel && <span className="font-semibold text-ds-on-surface">{t.deviceLabel}</span>} {label} 추출 완료
                    {t.timeLabel && <span className="ml-1 text-ds-on-surface-muted">({t.timeLabel}{t.requestedBy ? ` · ${t.requestedBy}` : ''})</span>}
                    {t.errorMessage && <span className="ml-1.5 text-status-warn" title={t.errorMessage}>· 일부만 수집됨: {t.errorMessage}</span>}
                  </span>
                  <button
                    onClick={() => downloadExportResult(t.id, downloadName)}
                    className="flex items-center gap-1 px-2 py-0.5 rounded-md text-11 font-semibold text-ds-slate hover:bg-ds-slate/10 transition-colors shrink-0"
                  >
                    <FileDown className="w-3 h-3" />다운로드
                  </button>
                  <button onClick={() => handleDeleteExportTask(t.id, `${t.deviceLabel} ${label} 추출`.trim())} aria-label="추출 결과 삭제" title="삭제" className="shrink-0 text-ds-on-surface-muted hover:text-ds-on-surface">
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              )
            }
            if (t.status === 'failure') {
              return (
                <div key={t.id} className="flex items-center gap-2">
                  <AlertCircle className="w-3.5 h-3.5 shrink-0 text-ds-error" />
                  <span className="text-11 text-ds-on-surface-variant shrink-0">
                    {t.deviceLabel && <span className="font-semibold">{t.deviceLabel}</span>} {exportTypeLabel(t.exportType)} 추출 실패
                  </span>
                  <span className="text-11 text-ds-error/80 truncate flex-1">{t.errorMessage ?? '알 수 없는 오류'}</span>
                  <button onClick={() => handleDeleteExportTask(t.id, `${t.deviceLabel} ${exportTypeLabel(t.exportType)} 추출(실패)`.trim())} aria-label="추출 기록 삭제" title="삭제" className="shrink-0 text-ds-on-surface-muted hover:text-ds-on-surface">
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              )
            }
            return (
              <div key={t.id} className="flex items-center gap-2">
                <Loader2 className="w-3.5 h-3.5 shrink-0 text-ds-tertiary animate-spin" />
                <span className="text-11 text-ds-on-surface-variant shrink-0">
                  {t.deviceLabel && <span className="font-semibold">{t.deviceLabel}</span>} {exportTypeLabel(t.exportType)} 추출
                </span>
                <span className="text-11 text-ds-on-surface-muted truncate flex-1">{t.step ?? '대기 중...'}</span>
                <span className="text-11 font-semibold tabular-nums text-ds-on-surface-variant shrink-0">
                  {t.progressCurrent} / {t.progressTotal}
                </span>
                <button
                  onClick={() => cancelExportMutation.mutate(t.id)}
                  disabled={cancelExportMutation.isPending}
                  className="shrink-0 text-11 font-semibold text-ds-error hover:bg-ds-error/10 rounded-md px-2 py-0.5 transition-colors disabled:opacity-50"
                >
                  취소
                </button>
              </div>
            )
          })}
        </div>
      )}

      {/* 장비 테이블 */}
      <div className="card rounded-xl flex flex-col overflow-hidden">
        <div className="shrink-0 px-5 pt-3 pb-2.5">
          {/* 첫 번째 줄: 제목 + 작업 버튼 + 검색 */}
          <div className="flex items-center justify-between gap-3">
            {/* 좌측: 제목 + 장비 수 */}
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-13 font-semibold text-ds-on-surface shrink-0">등록된 장비</span>
              {devices.length > 0 && (
                <span className="text-11 text-ds-on-surface-muted tabular-nums shrink-0">{devices.length}대</span>
              )}
            </div>

          {/* 우측: 작업 버튼(선택 시) + 검색 */}
          <div className="flex items-center gap-2 shrink-0">
            {/* 선택 시 작업 버튼 */}
            {sel > 0 && (
              <DeviceSelectionActions
                count={sel}
                onSync={handleBulkSync}
                onTestConnection={handleBulkTestConnection}
                onEdit={handleEdit}
                onOptions={() => setBulkOptionsOpen(true)}
                onGroup={() => setBulkGroupOpen(true)}
                onExport={() => setDirectExportOpen(true)}
                onDelete={handleBulkDelete}
                onClear={clearSelection}
              />
            )}

            <div className="flex items-center gap-1.5 bg-ds-surface-container-low rounded-lg px-2.5 py-1.5 border border-ds-outline-variant/10 focus-within:ring-2 focus-within:ring-ds-tertiary/40">
              <Search className="w-3 h-3 text-ds-on-surface-variant shrink-0" />
              <input
                value={quickFilter}
                onChange={(e) => setQuickFilter(e.target.value)}
                placeholder="장비명, IP, 그룹, 설명 검색"
                aria-label="장비 검색"
                className="text-xs bg-transparent outline-none text-ds-on-surface placeholder:text-ds-on-surface-muted w-72"
              />
              {quickFilter && (
                <button onClick={() => setQuickFilter('')} aria-label="검색어 지우기">
                  <XCircle className="w-3 h-3 text-ds-on-surface-variant hover:text-ds-on-surface" />
                </button>
              )}
            </div>
            <ColumnChooser hidden={hiddenColumns} onToggle={toggleColumn} />
          </div>
          </div>

          {/* 두 번째 줄: 그룹 필터 버튼 */}
          {(existingGroups.length > 0 || hasUngrouped) && (
            <div className="flex items-center gap-1.5 mt-2 flex-wrap">
              <button
                onClick={() => setGroupFilter(null)}
                className={`flex items-center gap-1 px-2.5 h-6 rounded-md text-11 font-semibold border transition-colors ${groupFilter === null ? 'bg-ds-slate/10 text-ds-slate border-ds-slate/30' : 'bg-ds-surface-container-low text-ds-on-surface-variant border-ds-outline-variant/20 hover:border-ds-outline-variant/40'}`}
              >
                전체
                <span className="tabular-nums opacity-60">{devices.length}</span>
              </button>
              {existingGroups.map((g) => (
                <button
                  key={g}
                  onClick={() => setGroupFilter(groupFilter === g ? null : g)}
                  className={`flex items-center gap-1 px-2.5 h-6 rounded-md text-11 font-semibold border transition-colors ${groupFilter === g ? 'bg-ds-slate/10 text-ds-slate border-ds-slate/30' : 'bg-ds-surface-container-low text-ds-on-surface-variant border-ds-outline-variant/20 hover:border-ds-outline-variant/40'}`}
                >
                  {g}
                  <span className="tabular-nums opacity-60">{groupCounts[g] ?? 0}</span>
                </button>
              ))}
              {hasUngrouped && (
                <button
                  onClick={() => setGroupFilter(groupFilter === '__ungrouped__' ? null : '__ungrouped__')}
                  className={`flex items-center gap-1 px-2.5 h-6 rounded-md text-11 font-semibold border transition-colors ${groupFilter === '__ungrouped__' ? 'bg-ds-slate/10 text-ds-slate border-ds-slate/30' : 'bg-ds-surface-container-low text-ds-on-surface-variant border-ds-outline-variant/20 hover:border-ds-outline-variant/40'}`}
                >
                  미분류
                  <span className="tabular-nums opacity-60">{groupCounts['__ungrouped__'] ?? 0}</span>
                </button>
              )}
            </div>
          )}
        </div>

        <AgGridWrapper<Device>
          ref={gridRef}
          columnDefs={columnDefs}
          rowData={devices}
          getRowId={rowIdFromId}
          quickFilterText={quickFilter}
          height="calc(100vh - 318px)"
          shrinkToRows
          loading={isLoading}
          noRowsText={devices.length === 0
            ? "등록된 장비가 없습니다. 우측 상단 '장비 등록'에서 직접 입력하거나 Excel로 일괄 등록하세요."
            : '조건에 맞는 장비가 없습니다. 검색어나 필터를 확인하세요.'}
          rowSelection={DEVICE_GRID_ROW_SELECTION}
          onSelectionChanged={setSelectedDevices}
          onFilterChanged={handleFilterChanged}
          defaultColDefOverride={DEVICE_GRID_DEFAULT_COL_DEF}
          fitColumns
          isExternalFilterPresent={isExternalFilterPresent}
          doesExternalFilterPass={doesExternalFilterPass}
          getRowStyle={deviceRowStyle}
        />
      </div>

      {/* 장비 폼 다이얼로그 */}
      <DeviceFormDialog
        key={`${editTarget ? `edit-${editTarget.id}` : 'new'}-${formSession}`}
        open={formOpen}
        onClose={() => { setFormOpen(false); setEditTarget(null) }}
        initial={editTarget ? {
          name: editTarget.name, ip_address: editTarget.ip_address, vendor: editTarget.vendor,
          username: editTarget.username, password: '', password_confirm: '',
          ha_peer_ip: editTarget.ha_peer_ip ?? '', model: editTarget.model ?? '',
          model_manual: editTarget.model_manual,
          group: editTarget.group ?? '', description: editTarget.description ?? '',
          collect_last_hit_date: editTarget.collect_last_hit_date,
          collect_nat_rules: editTarget.collect_nat_rules ?? false,
          use_ssh_for_last_hit_date: editTarget.use_ssh_for_last_hit_date,
          ssh_hit_command_mode: toSshHitCommandChoice(editTarget.ssh_hit_command_mode),
          ssh_hit_timeout: editTarget.ssh_hit_timeout?.toString() ?? '',
          hostname: editTarget.hostname ?? '', hostname_manual: editTarget.hostname_manual,
          uptime: editTarget.uptime ?? '',
          multi_vsys: editTarget.multi_vsys ?? '', multi_vsys_manual: editTarget.multi_vsys_manual,
          serial_number: editTarget.serial_number ?? '', serial_number_manual: editTarget.serial_number_manual,
          os_name: editTarget.os_name ?? '',
          os_version: editTarget.os_version ?? '', os_version_manual: editTarget.os_version_manual,
          install_date: editTarget.install_date ?? '',
          location_region: editTarget.location_region ?? '', location_building: editTarget.location_building ?? '',
          location_floor: editTarget.location_floor ?? '', location_room: editTarget.location_room ?? '',
          location_x: editTarget.location_x ?? '', location_y: editTarget.location_y ?? '', location_z: editTarget.location_z ?? '',
          policy_threshold: editTarget.policy_threshold?.toString() ?? '',
          policy_threshold_manual: editTarget.policy_threshold_manual,
          network_object_threshold: editTarget.network_object_threshold?.toString() ?? '',
          network_object_threshold_manual: editTarget.network_object_threshold_manual,
          network_group_threshold: editTarget.network_group_threshold?.toString() ?? '',
          network_group_threshold_manual: editTarget.network_group_threshold_manual,
          service_threshold: editTarget.service_threshold?.toString() ?? '',
          service_threshold_manual: editTarget.service_threshold_manual,
          service_group_threshold: editTarget.service_group_threshold?.toString() ?? '',
          service_group_threshold_manual: editTarget.service_group_threshold_manual,
        } : undefined}
        onSubmit={(data) => {
          const { policy_threshold, network_object_threshold, network_group_threshold, service_threshold, service_group_threshold, install_date, ssh_hit_command_mode, ssh_hit_timeout, ...rest } = data
          const toNum = (v: string) => v === '' ? undefined : Number(v)
          const payload = {
            ...rest,
            ssh_hit_command_mode: fromSshHitCommandChoice(ssh_hit_command_mode),
            ssh_hit_timeout: ssh_hit_timeout === '' ? null : Number(ssh_hit_timeout),
            install_date: install_date || undefined,
            policy_threshold: toNum(policy_threshold),
            network_object_threshold: toNum(network_object_threshold),
            network_group_threshold: toNum(network_group_threshold),
            service_threshold: toNum(service_threshold),
            service_group_threshold: toNum(service_group_threshold),
          }
          if (editTarget) {
            const updatePayload: DeviceUpdate = { ...payload }
            if (!data.password) { delete updatePayload.password; delete updatePayload.password_confirm }
            updateMutation.mutate({ id: editTarget.id, data: updatePayload })
          } else {
            createMutation.mutate(payload as DeviceCreate)
          }
        }}
        isPending={createMutation.isPending || updateMutation.isPending}
      />

      {/* 수집 옵션 일괄 수정 다이얼로그 */}
      <BulkOptionsDialog
        open={bulkOptionsOpen}
        onClose={() => setBulkOptionsOpen(false)}
        count={sel}
        initial={{
          collect_last_hit_date: selectedDevices.every(d => d.collect_last_hit_date),
          use_ssh_for_last_hit_date: selectedDevices.every(d => d.use_ssh_for_last_hit_date),
          // 선택이 비어 있어도(다이얼로그는 항상 렌더링됨) [0] 접근이 터지지 않도록 옵셔널 체이닝
          ssh_hit_command_mode: selectedDevices.every(d => d.ssh_hit_command_mode === selectedDevices[0]?.ssh_hit_command_mode)
            ? toSshHitCommandChoice(selectedDevices[0]?.ssh_hit_command_mode) : 'auto',
        }}
        onSubmit={handleBulkSetOptions}
      />

      {/* 직접 추출 다이얼로그 */}
      <DirectExportDialog
        open={directExportOpen}
        onClose={() => setDirectExportOpen(false)}
        devices={selectedDevices}
        onTasksStarted={handleExportTasksStarted}
      />

      {/* 그룹 일괄 설정 다이얼로그 */}
      <BulkGroupDialog
        open={bulkGroupOpen}
        onClose={() => setBulkGroupOpen(false)}
        count={sel}
        existingGroups={existingGroups}
        initial={isSingle ? (selectedDevices[0]?.group ?? '') : ''}
        onSubmit={handleBulkSetGroup}
      />

      {/* 장비 상세보기 다이얼로그 */}
      <DeviceDetailDialog
        device={detailTarget}
        onClose={() => setDetailTarget(null)}
        onEdit={(device) => { setDetailTarget(null); openForm(device) }}
      />

      <BulkResultDialog state={bulkState} onClose={closeBulk} />

      {/* 일괄 등록 다이얼로그 */}
      <Dialog open={bulkOpen} onOpenChange={setBulkOpen}>
        <DialogContent className="bg-ds-surface-container-lowest">
          <DialogHeader>
            <DialogTitle className="font-headline text-ds-on-surface">장비 일괄 등록</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-2">
            <p className="text-sm text-ds-on-surface-variant">Excel 파일을 업로드하여 여러 장비를 한번에 등록합니다.</p>
            <Input type="file" accept=".xlsx,.xls" onChange={(e) => setBulkFile(e.target.files?.[0] ?? null)} className="bg-white border-ds-outline-variant/30" />
          </div>
          <DialogFooter>
            <button onClick={() => setBulkOpen(false)} className="h-8 px-3 text-13 font-semibold text-ds-on-surface-variant hover:text-ds-on-surface transition-colors">취소</button>
            <Button
              variant="gradient"
              disabled={!bulkFile || bulkImportMutation.isPending}
              onClick={() => bulkFile && bulkImportMutation.mutate(bulkFile)}
            >
              {bulkImportMutation.isPending ? '등록 중…' : '등록'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

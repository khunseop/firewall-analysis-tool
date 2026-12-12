import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import type { ColDef } from '@ag-grid-community/core'
import { FileDown, Loader2, Repeat, Search } from 'lucide-react'
import { toast } from 'sonner'
import { apiClient } from '@/api/client'
import { listDevices } from '@/api/devices'
import { exportToExcel } from '@/api/firewall'
import { queryKeys } from '@/api/queryKeys'
import { AgGridWrapper } from '@/components/shared/AgGridWrapper'
import { DeviceSelector } from '@/components/shared/DeviceSelector'
import { EmptyState } from '@/components/shared/EmptyState'
import { PageHeader } from '@/components/shared/PageHeader'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useExportAction } from '@/hooks/useExportAction'
import { errorMessage } from '@/lib/errorMessage'
import { rowIdFromId } from '@/lib/utils'
import { useDeviceStore } from '@/store/deviceStore'
import { NAT_VENDORS } from './devices/constants'

interface NatRule {
  id: number
  device_id: number
  vsys: string | null
  seq: number | null
  rule_name: string
  enable: boolean
  from_zone: string | null
  to_zone: string | null
  to_interface: string | null
  source: string | null
  destination: string | null
  service: string | null
  src_translation_type: string | null
  src_translated: string | null
  bidirectional: boolean
  dst_translated_address: string | null
  dst_translated_port: string | null
  description: string | null
  collected_at: string
}

type NatRow = NatRule & { device_name: string; src_nat: string; dst_nat: string }

async function getNatRules(deviceIds: number[]): Promise<NatRule[]> {
  const params = new URLSearchParams()
  deviceIds.forEach((id) => params.append('device_ids', String(id)))
  const res = await apiClient.get<NatRule[]>(`/firewall/nat-rules?${params}`)
  return res.data
}

const SRC_TYPE: Record<string, string> = {
  'dynamic-ip-and-port': '동적 IP·포트',
  'dynamic-ip': '동적 IP',
  'static-ip': '고정 IP',
}

function srcNat(r: NatRule) {
  if (!r.src_translation_type) return ''
  const kind = SRC_TYPE[r.src_translation_type] ?? r.src_translation_type
  return r.src_translated ? `${kind}: ${r.src_translated}` : kind
}

function dstNat(r: NatRule) {
  if (!r.dst_translated_address && !r.dst_translated_port) return ''
  return `${r.dst_translated_address ?? '(그대로)'}${r.dst_translated_port ? `:${r.dst_translated_port}` : ''}`
}

const COLUMNS: ColDef<NatRow>[] = [
  { field: 'device_name', headerName: '장비', width: 150, pinned: 'left', filter: 'agTextColumnFilter' },
  { field: 'seq', headerName: '#', width: 64, pinned: 'left', filter: 'agNumberColumnFilter' },
  { field: 'rule_name', headerName: '정책명', width: 180, pinned: 'left', filter: 'agTextColumnFilter', cellClass: 'font-mono' },
  { field: 'enable', headerName: '활성', width: 72, cellDataType: false, valueFormatter: (p) => (p.value ? '활성' : '비활성'),
    cellClassRules: { 'text-ds-on-surface-muted': (p) => !p.value } },
  { field: 'from_zone', headerName: '출발 존', width: 110, filter: 'agTextColumnFilter' },
  { field: 'to_zone', headerName: '도착 존', width: 110, filter: 'agTextColumnFilter' },
  { field: 'source', headerName: '출발지', width: 190, filter: 'agTextColumnFilter', cellClass: 'font-mono' },
  { field: 'destination', headerName: '목적지', width: 190, filter: 'agTextColumnFilter', cellClass: 'font-mono' },
  { field: 'service', headerName: '서비스', width: 120, filter: 'agTextColumnFilter' },
  { field: 'src_nat', headerName: '출발지 변환', width: 230, filter: 'agTextColumnFilter', cellClass: 'font-mono' },
  { field: 'dst_nat', headerName: '목적지 변환', width: 170, filter: 'agTextColumnFilter', cellClass: 'font-mono' },
  { field: 'bidirectional', headerName: '양방향', width: 80, cellDataType: false, valueFormatter: (p) => (p.value ? '양방향' : '') },
  { field: 'to_interface', headerName: '나가는 인터페이스', width: 140, filter: 'agTextColumnFilter' },
  { field: 'vsys', headerName: 'VSYS', width: 80, filter: 'agTextColumnFilter' },
  { field: 'description', headerName: '설명', width: 220, filter: 'agTextColumnFilter' },
]

export function NatPage() {
  const deviceIds = useDeviceStore((s) => s.selectedIds)
  const [filter, setFilter] = useState('')
  const exporter = useExportAction()
  const { data: devices = [] } = useQuery({ queryKey: queryKeys.devices, queryFn: listDevices, staleTime: 5 * 60_000 })
  const query = useQuery({
    queryKey: queryKeys.natRules(deviceIds),
    queryFn: () => getNatRules(deviceIds),
    enabled: deviceIds.length > 0,
  })

  const rows = useMemo<NatRow[]>(() => {
    const names = new Map(devices.map((d) => [d.id, d.name]))
    return (query.data ?? []).map((r) => ({
      ...r,
      device_name: names.get(r.device_id) ?? `#${r.device_id}`,
      src_nat: srcNat(r),
      dst_nat: dstNat(r),
    }))
  }, [query.data, devices])

  const { noNatVendors, natOff } = useMemo(() => {
    const picked = devices.filter((d) => deviceIds.includes(d.id))
    const supported = picked.filter((d) => NAT_VENDORS.has(d.vendor))
    return {
      noNatVendors: picked.length - supported.length,
      natOff: supported.filter((d) => !d.collect_nat_rules).length,
    }
  }, [devices, deviceIds])

  const handleExport = () => exporter.run(async () => {
    try {
      await exportToExcel(rows.map((r) => ({
        장비: r.device_name, VSYS: r.vsys, '#': r.seq, 정책명: r.rule_name, 활성: r.enable ? '활성' : '비활성',
        '출발 존': r.from_zone, '도착 존': r.to_zone, 출발지: r.source, 목적지: r.destination, 서비스: r.service,
        '출발지 변환': r.src_nat, '목적지 변환': r.dst_nat, 양방향: r.bidirectional ? '양방향' : '',
        '나가는 인터페이스': r.to_interface, 설명: r.description,
      })), 'NAT정책')
    } catch (e) {
      toast.error(errorMessage(e, '엑셀을 만들지 못했습니다.'))
    }
  })

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="NAT"
        docSlug="nat"
        description="장비에서 수집한 NAT 정책입니다. 동기화할 때마다 새로 받으며, 지금은 Palo Alto만 수집합니다."
        actions={
          <>
            <DeviceSelector />
            <Button variant="subtle" onClick={handleExport} disabled={rows.length === 0 || exporter.busy}>
              {exporter.busy ? <Loader2 className="animate-spin" /> : <FileDown />}
              Excel
            </Button>
          </>
        }
      />

      <div className="card rounded-xl overflow-clip">
        {deviceIds.length === 0 ? (
          <EmptyState icon={Repeat} title="장비를 고르세요" description="오른쪽 위 장비 선택에서 NAT 정책을 볼 장비를 고릅니다." />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-3 px-4 pt-4">
              <div className="relative w-80">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-ds-on-surface-muted" aria-hidden="true" />
                <Input
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  placeholder="정책명·주소·변환 주소로 거르기"
                  aria-label="NAT 정책 거르기"
                  className="pl-8"
                />
              </div>
              <span className="text-xs text-ds-on-surface-variant tabular-nums">{rows.length.toLocaleString()}건</span>
              {noNatVendors > 0 && (
                <span className="text-11 text-ds-on-surface-muted">
                  고른 장비 중 {noNatVendors}대는 NAT 수집을 지원하지 않는 벤더라 비어 있습니다.
                </span>
              )}
              {natOff > 0 && (
                <span className="text-11 text-ds-on-surface-muted">
                  {natOff}대는 장비 설정에서 'NAT 정책 수집'이 꺼져 있어 동기화 때 NAT를 수집하지 않습니다.
                </span>
              )}
            </div>
            {query.isError ? (
              <p className="px-4 py-6 text-13 text-status-danger">{errorMessage(query.error, 'NAT 정책을 불러오지 못했습니다.')}</p>
            ) : (
              <div className="p-4">
                <AgGridWrapper<NatRow>
                  columnDefs={COLUMNS}
                  rowData={rows}
                  getRowId={rowIdFromId}
                  quickFilterText={filter}
                  height="calc(100vh - 290px)"
                  shrinkToRows
                  loading={query.isFetching}
                  loadingLabel="NAT 정책 불러오는 중…"
                  noRowsText="NAT 정책이 없습니다. Palo Alto 장비는 다음 동기화 때 수집됩니다."
                  rowHeight={34}
                />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

import { computed, onMounted, ref, watch, type Ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  fetchCrossSummary,
  fetchCrossChain,
  fetchConfirmationOverview,
  fetchConfirmationReports,
} from '@/api/backend-service'
import type { ConsumedReport, EntryRow } from '@/data/types'

export function useWorkbench(moduleKey: Ref<string>) {
  const meta = moduleMeta(moduleKey.value)
  const rows = ref<EntryRow[]>([])
  const total = ref(0)
  const errorMessage = ref('')
  const filters = ref<Record<string, string>>({})
  const filterFields = meta.fields.slice(0, 3)
  const showCreate = ref(false)
  const creating = ref(false)
  const createValues = ref<Record<string, string>>({})

  const showCrossFeatures = computed(() =>
    ['borehole_record', 'stratum_layer', 'soil_sample', 'lab_test',
     'in_situ_test', 'bearing_capacity', 'survey_report', 'project_register',
     'profile_section', 'parameter_stat', 'quality_check', 'data_archive',
     'sample_confirmation']
     .includes(meta.key),
  )

  const crossSummary = ref<any>(null)
  const selectedRow = ref<EntryRow | null>(null)
  const rowCrossChain = ref<any>(null)

  const stats = computed(() => {
    if (meta.key === 'sample_confirmation') {
      return [
        { label: meta.metrics[0], value: total.value },
        { label: meta.metrics[1], value: rows.value.filter((row) => row.status === '项目暂挂').length },
        { label: meta.metrics[2], value: rows.value.filter((row) => row.status === '已确认').length },
      ]
    }
    if (meta.key === 'lab_test') {
      return [
        { label: meta.metrics[0], value: total.value },
        {
          label: meta.metrics[1],
          value: rows.value.filter((row) => ['已报告', '已复核'].includes(String(row.status))).length,
        },
        { label: meta.metrics[2], value: rows.value.filter((row) => row.status === '待复核').length },
      ]
    }
    return [
      { label: meta.metrics[0], value: total.value },
      { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
      {
        label: meta.metrics[2],
        value: rows.value.filter(
          (row) => row.status === (meta.statuses.includes('已确认')
            ? '已确认' : meta.statuses[meta.statuses.length - 1])
        ).length,
      },
    ]
  })

  const statusSummary = computed(() =>
    meta.statuses.map((status) => ({
      status,
      count: rows.value.filter((row) => String(row.status) === status).length,
    })),
  )

  const boreholeProgress = computed(() => {
    if (meta.key !== 'borehole_record') return []
    return rows.value.map((row) => {
      const statusIdx = meta.statuses.indexOf(String(row.status))
      const pct = Math.max(statusIdx * 33, 10)
      const colors = ['#9ca3af', '#3b82f6', '#22c55e', '#8b5cf6']
      return {
        id: String(row['钻孔编号'] || ''),
        status: String(row.status || ''),
        depth: String(row['钻孔深度'] || ''),
        pct: Math.min(pct, 100),
        color: colors[statusIdx] || '#9ca3af',
      }
    })
  })

  const stratumVisualData = computed(() => {
    if (meta.key !== 'stratum_layer') return []
    const soilColors: Record<string, string> = {
      '填土': '#d4a574', '粉质粘土': '#c9a96e', '粘土': '#b8860b',
      '砂土': '#f4a460', '卵石': '#808080', '基岩': '#2f4f4f',
      '粉土': '#deb887', '淤泥': '#2e4057', '圆砾': '#a0a0a0',
    }
    return rows.value.map((row) => {
      const depth = parseFloat(String(row['层底深度'] || '0').replace('m', '')) || 10
      const soil = String(row['岩土名称'] || '')
      const color = soilColors[soil] || '#c9a96e'
      return { name: soil, depth: String(row['层底深度'] || ''), height: Math.max(depth * 6, 40), color }
    })
  })

  const testLinkageData = computed(() => {
    if (meta.key !== 'lab_test') return []
    return rows.value.map((row) => ({
      id: String(row['试验编号'] || ''),
      sampleId: String(row['样品编号'] || ''),
      project: String(row['试验项目'] || ''),
      result: String(row['试验结果'] || ''),
      status: String(row.status || ''),
      origin: String(row['原报告编号'] || row['试验编号'] || ''),
      batch: Number(row['重做批次'] || 0),
      issueState: String(row['报告发放状态'] || '正常发放'),
      review: String(row['复核结论'] || ''),
      statusClass:
        String(row.status) === '已报告' || String(row.status) === '已复核'
          ? 'done'
          : String(row.status) === '待复核' || String(row.status) === '重做中'
            ? 'in-progress'
            : 'pending',
    }))
  })

  // 土样确认：报告重做链（原报告 → 重做记录 → 复核结果）与回执凭据
  const confirmationBoard = ref<any>(null)
  const receiptReports = ref<any>(null)
  const receiveCodes = ref<string[]>([])
  const showReceive = ref(false)
  const receiveTarget = ref<EntryRow | null>(null)

  // 室内试验：录入（重做）结果
  const showResultEntry = ref(false)
  const resultTarget = ref<EntryRow | null>(null)
  const resultValues = ref<Record<string, string>>({ 试验结果: '', 试验日期: '', 试验人: '', 备注说明: '' })
  const returnMode = ref(false)

  function openResultEntry(row: EntryRow) {
    resultTarget.value = row
    resultValues.value = {
      试验结果: String(row['试验结果'] || ''),
      试验日期: String(row['试验日期'] || ''),
      试验人: String(row['试验人'] || ''),
      备注说明: String(row['备注说明'] || ''),
    }
    showResultEntry.value = true
  }

  async function submitResultEntry() {
    if (!resultTarget.value) return
    const row = resultTarget.value
    await runAction('录入结果', row, { values: resultValues.value })
    showResultEntry.value = false
    resultTarget.value = null
  }

  const reportChainData = computed(() => {
    if (meta.key !== 'lab_test') return []
    const chains = new Map<string, any[]>()
    for (const row of rows.value) {
      const key = String(row['原报告编号'] || row['试验编号'] || '')
      const list = chains.get(key) ?? []
      list.push({
        code: String(row['试验编号'] || ''),
        project: String(row['试验项目'] || ''),
        result: String(row['试验结果'] || ''),
        status: String(row.status || ''),
        version: Number(row['报告版本'] || 1),
        batch: Number(row['重做批次'] || 0),
        issueState: String(row['报告发放状态'] || '正常发放'),
        review: String(row['复核结论'] || ''),
      })
      chains.set(key, list)
    }
    return Array.from(chains, ([origin, items]) => ({
      origin,
      items: items.sort((a, b) => a.version - b.version),
    }))
  })

  function statusBadge(status: string): string {
    const map: Record<string, string> = {
      '待立项': 'badge-pending', '已立项': 'badge-active', '勘察中': 'badge-progress', '已结题': 'badge-done',
      '待开孔': 'badge-pending', '钻进中': 'badge-progress', '已终孔': 'badge-active', '已封孔': 'badge-done',
      '已报告': 'badge-done', '已复核': 'badge-done', '已通过': 'badge-done', '已发布': 'badge-done',
      '已归档': 'badge-done', '已备份': 'badge-done',
      '待复核': 'badge-progress', '重做中': 'badge-progress',
      '待接件': 'badge-pending', '接件中': 'badge-active', '项目暂挂': 'badge-pending', '已确认': 'badge-done',
    }
    return map[status] || ''
  }

  function resetFilters() {
    filters.value = {}
    void reload()
  }

  async function exportRows() {
    errorMessage.value = ''
    try {
      await downloadEntries(meta.key, filters.value)
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '导出失败'
    }
  }

  function openCreate() {
    createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
    errorMessage.value = ''
    showCreate.value = true
  }

  async function submitCreate() {
    creating.value = true
    errorMessage.value = ''
    try {
      const result = await createEntry(meta.key, createValues.value)
      if (!result.ok) throw new Error(result.message)
      showCreate.value = false
      await reload()
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '登记失败'
    } finally {
      creating.value = false
    }
  }

  async function runAction(
    action: string,
    row: EntryRow,
    extra?: { reports?: string[]; values?: Record<string, string> },
  ) {
    errorMessage.value = ''
    try {
      const result = await applyAction(meta.key, Number(row.id), action, extra)
      if (!result.ok) throw new Error(result.message)
      await reload()
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '操作失败'
    }
  }

  // ---- 土样确认工作台 ----

  async function loadConfirmationBoard(sampleId: string) {
    errorMessage.value = ''
    try {
      confirmationBoard.value = await fetchConfirmationOverview(sampleId)
    } catch (error) {
      confirmationBoard.value = null
      errorMessage.value = error instanceof Error ? error.message : '确认工作台加载失败'
    }
  }

  async function openReceiptReports(row: EntryRow) {
    errorMessage.value = ''
    try {
      receiptReports.value = await fetchConfirmationReports(Number(row.id))
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '回执报告打开失败'
    }
  }

  async function openReceive(row: EntryRow) {
    receiveTarget.value = row
    receiveCodes.value = []
    returnMode.value = false
    showReceive.value = true
    await loadConfirmationBoard(String(row['样品编号'] || ''))
  }

  async function openReturn(row: EntryRow) {
    receiveTarget.value = row
    receiveCodes.value = []
    returnMode.value = true
    showReceive.value = true
    await loadConfirmationBoard(String(row['样品编号'] || ''))
  }

  function toggleReceiveCode(code: string) {
    if (receiveCodes.value.includes(code)) {
      receiveCodes.value = receiveCodes.value.filter((item) => item !== code)
    } else {
      receiveCodes.value = [...receiveCodes.value, code]
    }
  }

  async function submitReceive(action?: string) {
    if (!receiveTarget.value) return
    const row = receiveTarget.value
    const finalAction = action || (returnMode.value ? '退回报告' : '接件登记')
    await runAction(finalAction, row, { reports: receiveCodes.value })
    showReceive.value = false
    receiveTarget.value = null
    returnMode.value = false
    if (meta.key === 'sample_confirmation') {
      const sampleId = String(row['样品编号'] || '')
      if (sampleId) await loadConfirmationBoard(sampleId)
    }
  }

  function heldReports(row: EntryRow): ConsumedReport[] {
    return (row['已消费报告'] as unknown as ConsumedReport[]) || []
  }

  async function loadCrossSummary() {
    errorMessage.value = ''
    try {
      crossSummary.value = await fetchCrossSummary(meta.key)
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '链路摘要加载失败'
    }
  }

  async function rowClick(row: EntryRow) {
    selectedRow.value = row
    errorMessage.value = ''
    try {
      rowCrossChain.value = await fetchCrossChain(meta.key, Number(row.id))
    } catch {
      rowCrossChain.value = null
    }
  }

  let requestNumber = 0
  async function reload() {
    const current = ++requestNumber
    errorMessage.value = ''
    try {
      const payload = await listEntries(meta.key, filters.value)
      if (current !== requestNumber) return
      rows.value = payload.items
      total.value = payload.total
    } catch (error) {
      if (current === requestNumber)
        errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
    }
  }

  onMounted(() => {
    void reload()
    void loadCrossSummary()
  })
  watch(moduleKey, () => {
    void reload()
    void loadCrossSummary()
  })

  return {
    meta,
    rows,
    total,
    errorMessage,
    filters,
    filterFields,
    showCreate,
    creating,
    createValues,
    showCrossFeatures,
    crossSummary,
    selectedRow,
    rowCrossChain,
    stats,
    statusSummary,
    boreholeProgress,
    stratumVisualData,
    testLinkageData,
    reportChainData,
    confirmationBoard,
    receiptReports,
    receiveCodes,
    showReceive,
    receiveTarget,
    showResultEntry,
    resultTarget,
    resultValues,
    returnMode,
    statusBadge,
    resetFilters,
    exportRows,
    openCreate,
    submitCreate,
    runAction,
    loadCrossSummary,
    rowClick,
    reload,
    loadConfirmationBoard,
    openReceiptReports,
    openReceive,
    openReturn,
    toggleReceiveCode,
    submitReceive,
    heldReports,
    openResultEntry,
    submitResultEntry,
  }
}
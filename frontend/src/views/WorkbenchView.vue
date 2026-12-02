<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
        <button v-if="showCrossFeatures" class="btn accent" data-testid="cross-chain" type="button" @click="loadCrossSummary">
          跨模块链路
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <!-- 钻孔进度看板 (borehole_record 专属) -->
    <div v-if="meta.key === 'borehole_record'" class="dashboard-section">
      <h3>钻孔进度看板</h3>
      <div class="progress-board">
        <div v-for="(bh, idx) in boreholeProgress" :key="idx" class="progress-bar-row">
          <span class="bh-label">{{ bh.id }}</span>
          <div class="progress-track">
            <div class="progress-fill" :style="{ width: bh.pct + '%', backgroundColor: bh.color }"></div>
          </div>
          <span class="bh-status">{{ bh.status }}</span>
          <span class="bh-depth">{{ bh.depth }}m</span>
        </div>
      </div>
    </div>

    <!-- 地层可视化 (stratum_layer 专属) -->
    <div v-if="meta.key === 'stratum_layer'" class="dashboard-section">
      <h3>地层柱状可视化</h3>
      <div class="stratum-viz">
        <div v-for="(layer, idx) in stratumVisualData" :key="idx" class="stratum-bar"
             :style="{ height: layer.height + 'px', backgroundColor: layer.color }">
          <span class="stratum-name">{{ layer.name }}</span>
          <span class="stratum-depth">{{ layer.depth }}m</span>
        </div>
      </div>
    </div>

    <!-- 试验数据联动 (lab_test 专属) -->
    <div v-if="meta.key === 'lab_test'" class="dashboard-section">
      <h3>试验数据联动</h3>
      <div class="test-linkage">
        <div v-for="(test, idx) in testLinkageData" :key="idx" class="linkage-card">
          <div class="linkage-header">
            <strong>{{ test.id }}</strong>
            <span :class="'badge ' + test.statusClass">{{ test.status }}</span>
          </div>
          <div class="linkage-body">
            <span>样品: {{ test.sampleId }}</span>
            <span>项目: {{ test.project }}</span>
            <span v-if="test.result">结果: {{ test.result }}</span>
            <span>原报告: {{ test.origin }}<template v-if="test.batch">（重做第{{ test.batch }}次）</template></span>
            <span :class="test.issueState === '暂缓发放' ? 'hold-tag' : 'open-tag'">
              发放状态: {{ test.issueState }}
            </span>
            <span v-if="test.review">复核: {{ test.review }}</span>
          </div>
        </div>
      </div>
      <h4 class="chain-title">原报告 → 重做记录 → 复核结果</h4>
      <div v-for="chain in reportChainData" :key="chain.origin" class="redo-chain">
        <span class="chain-origin">{{ chain.origin }}</span>
        <template v-for="(node, i) in chain.items" :key="node.code">
          <span class="chain-node" :class="{ held: node.issueState === '暂缓发放' }">
            {{ node.code }}（{{ node.result || '待录入' }} · {{ node.status }}）
          </span>
          <span v-if="i < chain.items.length - 1" class="chain-arrow">→</span>
        </template>
      </div>
    </div>

    <!-- 土样确认工作台 (sample_confirmation 专属) -->
    <div v-if="meta.key === 'sample_confirmation'" class="dashboard-section confirm-board">
      <h3>确认工作台 — 报告接件与凭据追踪</h3>
      <div class="confirm-toolbar">
        <label class="filter-item">
          <span>样品编号</span>
          <input v-model="boardSampleId" data-testid="confirm-sample-input" placeholder="如 S17" @keyup.enter="loadConfirmationBoard(boardSampleId)" />
        </label>
        <button class="btn primary" type="button" @click="loadConfirmationBoard(boardSampleId)">载入样品</button>
      </div>
      <template v-if="confirmationBoard">
        <h4>可接件合格报告（每项一份，暂缓发放/待复核不可领取）</h4>
        <div class="report-pool">
          <span v-for="rep in confirmationBoard.eligible_reports" :key="rep.报告编号"
                class="report-pill" :class="{ held: rep.报告发放状态 === '暂缓发放' }">
            {{ rep.报告编号 }} · {{ rep.试验项目 }} · {{ rep.试验结果 }} · {{ rep.状态 }} · {{ rep.报告发放状态 }}
          </span>
        </div>
        <h4>报告重做链</h4>
        <div v-for="(items, origin) in confirmationBoard.report_chains" :key="origin" class="redo-chain">
          <span class="chain-origin">{{ origin }}</span>
          <template v-for="(node, i) in items" :key="node.试验编号">
            <span class="chain-node" :class="{ held: node.报告发放状态 === '暂缓发放' }">
              {{ node.试验编号 }}（{{ node.试验结果 || '待录入' }} · {{ node.status }}）
            </span>
            <span v-if="i < items.length - 1" class="chain-arrow">→</span>
          </template>
        </div>
      </template>
    </div>

    <!-- 跨模块链路摘要面板 -->
    <div v-if="crossSummary" class="dashboard-section cross-chain-panel">
      <h3>跨模块链路摘要</h3>
      <div class="chain-stats">
        <span class="chain-item">链路深度: {{ crossSummary.chain_depth }}</span>
        <span class="chain-item" :class="{ broken: !crossSummary.chain_valid }">
          {{ crossSummary.chain_valid ? '链路完整' : '链路断裂: ' + crossSummary.broken_at }}
        </span>
        <span class="chain-item">子记录: {{ crossSummary.children_count }}</span>
      </div>
      <div v-if="crossSummary.children_summary" class="children-list">
        <span v-for="(cnt, module) in crossSummary.children_summary" :key="module" class="child-tag">
          {{ module }}: {{ cnt }}
        </span>
      </div>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)"
            @click="rowClick(row)" class="clickable-row">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            <span :class="statusBadge(String(row.status))">{{ row.status }}</span>
            <span v-if="row.abnormal" class="abnormal-dot" title="异常标记">!</span>
          </td>
          <td class="row-actions">
            <template v-if="meta.key === 'sample_confirmation'">
              <button class="link" type="button" data-testid="action-receive"
                      @click.stop="openReceive(row)">接件登记</button>
              <button class="link" type="button"
                      @click.stop="openReturn(row)">退回报告</button>
              <button class="link" type="button"
                      @click.stop="runAction('提交确认', row)">提交确认</button>
              <button class="link" type="button" data-testid="open-receipt-reports"
                      @click.stop="openReceiptReports(row)">回执溯源</button>
            </template>
            <template v-else-if="meta.key === 'lab_test'">
              <button class="link" type="button"
                      @click.stop="runAction('开始试验', row)">开始试验</button>
              <button class="link" type="button" data-testid="open-result-entry"
                      @click.stop="openResultEntry(row)">录入结果</button>
              <button class="link" type="button"
                      @click.stop="runAction('提交报告', row)">提交报告</button>
              <button class="link" type="button"
                      @click.stop="runAction('申请重做', row)">申请重做</button>
              <button class="link" type="button"
                      @click.stop="runAction('重做登记', row)">重做登记</button>
              <button class="link" type="button"
                      @click.stop="runAction('复核通过', row)">复核通过</button>
              <button class="link" type="button"
                      @click.stop="runAction('复核不通过', row)">复核不通过</button>
            </template>
            <button
              v-else
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click.stop="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <!-- 记录详情/联动弹窗 -->
    <div v-if="selectedRow" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal wide-modal">
        <h3>{{ meta.entity }}详情 — {{ selectedRow[meta.fields[0]] }}</h3>
        <div class="detail-grid">
          <div v-for="field in meta.fields" :key="field" class="detail-field">
            <label>{{ field }}</label>
            <span>{{ selectedRow[field] || '—' }}</span>
          </div>
        </div>
        <div v-if="rowCrossChain" class="detail-chain">
          <h4>数据链路追溯</h4>
          <div class="chain-path">
            <span v-for="(node, idx) in rowCrossChain.chain" :key="idx" class="chain-node">
              {{ node.module }}
              <span v-if="idx < rowCrossChain.chain.length - 1" class="chain-arrow">&rarr;</span>
            </span>
          </div>
        </div>
        <div v-if="meta.key === 'sample_confirmation'" class="receipt-credentials">
          <h4>本次实际消费的报告凭据</h4>
          <table class="data-table inner-table">
            <thead>
              <tr><th>试验项目</th><th>报告编号</th><th>试验结果</th><th>版本/重做</th><th>领取时发放状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in heldReports(selectedRow)" :key="item.报告编号">
                <td>{{ item.试验项目 }}</td>
                <td>{{ item.报告编号 }}</td>
                <td>{{ item.试验结果 }}</td>
                <td>v{{ item.报告版本 }}<template v-if="item.重做批次"> / 第{{ item.重做批次 }}次重做</template></td>
                <td>{{ item.领取时发放状态 }}</td>
              </tr>
              <tr v-if="!heldReports(selectedRow).length">
                <td colspan="5" class="empty-state">尚未接件任何报告</td>
              </tr>
            </tbody>
          </table>
          <p v-if="selectedRow['待补项目']" class="hold-note">
            待补项目：{{ selectedRow['待补项目'] }}（指向正在重做的试验，已接件报告无须重新提交）
          </p>
        </div>
        <button class="btn" type="button" @click="selectedRow = null; rowCrossChain = null">关闭</button>
      </div>
    </div>

    <!-- 接件/退回弹窗：接件选择合格报告，退回选择已持有的凭据 -->
    <div v-if="showReceive && receiveTarget" class="modal-backdrop" data-testid="receive-modal">
      <div class="modal wide-modal">
        <h3>{{ returnMode ? '退回报告' : '接件登记' }} — {{ receiveTarget['回执编号'] }}（样品 {{ receiveTarget['样品编号'] }}）</h3>
        <p class="page-desc">
          <template v-if="returnMode">勾选要退回的试验项目；未退回的报告（如压缩）继续保留，无须重新提交。</template>
          <template v-else>仅可领取正常发放的合格报告；每个试验项目只能接一份；已被其他回执领取的报告不可借用。</template>
        </p>
        <div v-if="returnMode" class="receive-pool">
          <label v-for="item in heldReports(receiveTarget)" :key="item.报告编号" class="receive-option">
            <input type="checkbox" :value="item.报告编号" :checked="receiveCodes.includes(item.报告编号)"
                   @change="toggleReceiveCode(item.报告编号)" />
            <span>
              <strong>{{ item.报告编号 }}</strong>
              （{{ item.试验项目 }} · 结果 {{ item.试验结果 }} · v{{ item.报告版本 }}）
            </span>
          </label>
          <p v-if="!heldReports(receiveTarget).length" class="empty-state">本回执当前没有已接件的报告</p>
        </div>
        <div v-else-if="confirmationBoard" class="receive-pool">
          <label v-for="rep in confirmationBoard.eligible_reports" :key="rep.报告编号" class="receive-option">
            <input type="checkbox" :value="rep.报告编号" :checked="receiveCodes.includes(rep.报告编号)"
                   @change="toggleReceiveCode(rep.报告编号)" />
            <span>
              <strong>{{ rep.报告编号 }}</strong>
              （{{ rep.试验项目 }} · 结果 {{ rep.试验结果 }} · {{ rep.状态 }} · {{ rep.报告发放状态 }}）
            </span>
          </label>
          <p v-if="!confirmationBoard.eligible_reports.length" class="empty-state">
            该样品当前没有可领取的合格报告（可能正在重做或待复核）
          </p>
        </div>
        <p v-else class="page-desc">正在载入样品 {{ receiveTarget['样品编号'] }} 的报告清单…</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showReceive = false">取消</button>
          <button class="btn primary" data-testid="submit-receive" type="button"
                  :disabled="!receiveCodes.length" @click="submitReceive()">
            {{ returnMode ? '确认退回' : '确认接件' }}（{{ receiveCodes.length }} 份）
          </button>
        </div>
      </div>
    </div>

    <!-- 回执溯源弹窗：打开当次使用的两份报告及现行重做链 -->
    <div v-if="receiptReports" class="modal-backdrop" data-testid="receipt-reports-modal">
      <div class="modal wide-modal">
        <h3>回执溯源 — {{ receiptReports['回执编号'] }}</h3>
        <p class="page-desc">
          样品 {{ receiptReports['样品编号'] }} · 状态 {{ receiptReports.status }}
          <template v-if="receiptReports['确认日期']"> · 确认日期 {{ receiptReports['确认日期'] }}</template>
        </p>
        <h4>当次实际消费的报告（冻结快照）</h4>
        <table class="data-table inner-table">
          <thead>
            <tr><th>试验项目</th><th>报告编号</th><th>试验结果</th><th>原报告编号</th><th>复核结论</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in receiptReports.consumed_snapshot" :key="item.报告编号">
              <td>{{ item.试验项目 }}</td>
              <td>{{ item.报告编号 }}</td>
              <td>{{ item.试验结果 }}</td>
              <td>{{ item.原报告编号 }}</td>
              <td>{{ item.复核结论 || '—' }}</td>
            </tr>
          </tbody>
        </table>
        <h4>现行报告链（原报告/重做/复核的最新状态）</h4>
        <div v-for="(chain, origin) in receiptReports.current_report_chains" :key="origin" class="redo-chain">
          <span class="chain-origin">{{ origin }}</span>
          <template v-for="(node, i) in chain" :key="node.试验编号">
            <span class="chain-node" :class="{ held: node.报告发放状态 === '暂缓发放' }">
              {{ node.试验编号 }}（{{ node.试验结果 || '待录入' }} · {{ node.status }}）
            </span>
            <span v-if="i < chain.length - 1" class="chain-arrow">→</span>
          </template>
        </div>
        <button class="btn" type="button" @click="receiptReports = null">关闭</button>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 室内试验：录入（重做）结果弹窗 -->
    <div v-if="showResultEntry && resultTarget" class="modal-backdrop" data-testid="result-entry-modal">
      <form class="modal" @submit.prevent="submitResultEntry">
        <h3>录入试验结果 — {{ resultTarget['试验编号'] }}</h3>
        <p class="page-desc">
          样品 {{ resultTarget['样品编号'] }} · 项目 {{ resultTarget['试验项目'] }}
          <template v-if="resultTarget['重做批次']"> · 重做第{{ resultTarget['重做批次'] }}次</template>
        </p>
        <label class="create-field">
          <span>试验结果（如直剪 0.46）</span>
          <input v-model="resultValues['试验结果']" data-testid="result-input" required />
        </label>
        <label class="create-field">
          <span>试验日期</span>
          <input v-model="resultValues['试验日期']" placeholder="2026-11-25" />
        </label>
        <label class="create-field">
          <span>试验人</span>
          <input v-model="resultValues['试验人']" />
        </label>
        <label class="create-field">
          <span>备注说明</span>
          <input v-model="resultValues['备注说明']" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showResultEntry = false">取消</button>
          <button class="btn primary" data-testid="submit-result" type="submit">保存结果</button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref, toRef } from 'vue'
import { useWorkbench } from '@/composables/useWorkbench'

const props = defineProps<{ moduleKey: string }>()
const moduleKeyRef = toRef(props, 'moduleKey')

const {
  meta, rows, total, errorMessage, filters, filterFields,
  showCreate, creating, createValues, showCrossFeatures,
  crossSummary, selectedRow, rowCrossChain,
  stats, statusSummary, boreholeProgress, stratumVisualData,
  testLinkageData, reportChainData, confirmationBoard, receiptReports,
  receiveCodes, showReceive, receiveTarget,
  showResultEntry, resultTarget, resultValues, returnMode,
  statusBadge,
  resetFilters, exportRows, openCreate, submitCreate,
  runAction, loadCrossSummary, rowClick, reload,
  loadConfirmationBoard, openReceiptReports, openReceive, openReturn,
  toggleReceiveCode, submitReceive, heldReports,
  openResultEntry, submitResultEntry,
} = useWorkbench(moduleKeyRef)

const boardSampleId = ref('S17')

onMounted(() => {
  if (props.moduleKey === 'sample_confirmation') {
    void loadConfirmationBoard(boardSampleId.value)
  }
})
</script>

<style scoped>
.dashboard-section {
  margin: 12px 0;
  padding: 12px 16px;
  background: var(--card-bg, #f8fafc);
  border: 1px solid var(--border-color, #e2e8f0);
  border-radius: 8px;
}
.progress-board { display: flex; flex-direction: column; gap: 8px; }
.progress-bar-row { display: flex; align-items: center; gap: 10px; }
.bh-label { min-width: 90px; font-weight: 600; font-size: 13px; }
.progress-track { flex: 1; height: 10px; background: #e5e7eb; border-radius: 5px; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 5px; transition: width 0.4s; }
.bh-status { min-width: 70px; font-size: 12px; color: #6b7280; }
.bh-depth { min-width: 50px; font-size: 12px; color: #374151; text-align: right; }

.stratum-viz { display: flex; flex-direction: column-reverse; border-left: 2px solid #374151; border-bottom: 2px solid #374151; min-height: 200px; padding: 0 8px; }
.stratum-bar { display: flex; flex-direction: column; justify-content: center; align-items: center; border: 1px solid rgba(0,0,0,0.15); border-radius: 3px 3px 0 0; min-width: 120px; transition: all 0.2s; }
.stratum-bar:hover { opacity: 0.85; transform: scaleX(1.05); }
.stratum-name { font-size: 12px; font-weight: 600; color: #1f2937; }
.stratum-depth { font-size: 11px; color: #4b5563; }

.test-linkage { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px; }
.linkage-card { padding: 10px; background: #fff; border: 1px solid #e5e7eb; border-radius: 6px; }
.linkage-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.linkage-body { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: #6b7280; }
.badge { padding: 1px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; }
.badge.done { background: #dcfce7; color: #166534; }
.badge.in-progress { background: #dbeafe; color: #1e40af; }
.badge.pending { background: #fef3c7; color: #92400e; }

.cross-chain-panel { background: #f0fdf4; border-color: #bbf7d0; }
.chain-stats { display: flex; gap: 16px; flex-wrap: wrap; }
.chain-item { font-size: 13px; color: #374151; }
.chain-item.broken { color: #dc2626; font-weight: 600; }
.children-list { margin-top: 8px; display: flex; gap: 6px; flex-wrap: wrap; }
.child-tag { padding: 2px 8px; background: #dbeafe; border-radius: 10px; font-size: 11px; color: #1e40af; }

.wide-modal { max-width: 640px; }
.detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 12px 0; }
.detail-field { display: flex; flex-direction: column; }
.detail-field label { font-size: 11px; color: #9ca3af; }
.detail-field span { font-size: 14px; color: #1f2937; }
.detail-chain { margin: 12px 0; padding: 10px; background: #f0fdf4; border-radius: 6px; }
.chain-path { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.chain-node { font-size: 12px; padding: 2px 6px; background: #dbeafe; border-radius: 4px; color: #1e40af; }
.chain-arrow { color: #9ca3af; margin: 0 2px; }

.clickable-row { cursor: pointer; }
.clickable-row:hover { background: #f0fdf4; }

.abnormal-dot { display: inline-block; width: 8px; height: 8px; background: #ef4444; border-radius: 50%; margin-left: 6px; vertical-align: middle; }

.badge-pending { color: #92400e; font-weight: 600; }
.badge-active { color: #1e40af; font-weight: 600; }
.badge-progress { color: #047857; font-weight: 600; }
.badge-done { color: #6b7280; }

/* 报告重做链与确认凭据 */
.chain-title { margin: 12px 0 6px; font-size: 13px; color: #374151; }
.redo-chain { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; padding: 6px 0; border-bottom: 1px dashed #e5e7eb; }
.chain-origin { font-weight: 700; font-size: 12px; color: #0f172a; min-width: 110px; }
.chain-node { font-size: 12px; padding: 3px 8px; background: #dcfce7; border-radius: 12px; color: #166534; }
.chain-node.held { background: #fef3c7; color: #92400e; }
.chain-arrow { color: #94a3b8; font-size: 12px; }
.hold-tag { color: #b45309; font-weight: 600; }
.open-tag { color: #166534; }

.confirm-board { background: #fffbeb; border-color: #fde68a; }
.confirm-toolbar { display: flex; gap: 10px; align-items: flex-end; margin-bottom: 10px; }
.report-pool { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0 12px; }
.report-pill { font-size: 12px; padding: 4px 10px; border-radius: 12px; background: #dbeafe; color: #1e40af; }
.report-pill.held { background: #fef3c7; color: #92400e; }

.receive-pool { display: flex; flex-direction: column; gap: 8px; margin: 10px 0; }
.receive-option { display: flex; gap: 8px; align-items: center; padding: 8px 10px; border: 1px solid #e5e7eb; border-radius: 6px; cursor: pointer; font-size: 13px; }
.receive-option:hover { background: #f0fdf4; }

.receipt-credentials { margin: 12px 0; }
.inner-table { margin: 8px 0; }
.inner-table th, .inner-table td { font-size: 12px; padding: 6px 8px; }
.hold-note { color: #b45309; font-size: 13px; font-weight: 600; }
</style>
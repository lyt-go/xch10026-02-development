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
          </div>
        </div>
      </div>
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

    <!-- 分析依据候选单 (bearing_capacity 专属)：先核对证据再开始分析 -->
    <div v-if="meta.key === 'bearing_capacity'" class="dashboard-section candidate-panel">
      <h3>{{ meta.candidates?.label }}</h3>
      <div class="candidate-toolbar">
        <label class="filter-item">
          <span>测试钻孔</span>
          <input v-model="candidateBorehole" data-testid="candidate-borehole" placeholder="按钻孔编号核对本孔测试" />
        </label>
        <button class="btn" type="button" data-testid="load-candidates" @click="loadCandidates(candidateBorehole)">
          核对候选
        </button>
        <span v-if="candidateError" class="error-text">{{ candidateError }}</span>
      </div>
      <div v-if="candidates" class="candidate-groups">
        <div class="candidate-group">
          <h4>可用（{{ candidates.候选.length }}）</h4>
          <div v-for="item in candidates.候选" :key="item.测试编号" class="candidate-card"
               :class="{ picked: selectedCandidate === item.测试编号 }" :data-testid="`candidate-${item.测试编号}`">
            <div class="candidate-head">
              <strong>{{ item.测试编号 }}</strong>
              <span class="candidate-tag ok">{{ item.资格 }}</span>
            </div>
            <div class="candidate-body">
              <span>{{ item.测试类型 }} / {{ item.测试深度 }} / {{ item.测试结果 }}</span>
              <span>证据：{{ item.凭据.核准状态 }} · 原始数据{{ item.凭据.原始数据 }} · 签字页{{ item.凭据.签字页 }}</span>
              <span class="mono">{{ item.凭据.凭据编号 }}</span>
            </div>
            <div class="candidate-actions">
              <button class="btn" type="button" :data-testid="`pick-${item.测试编号}`" @click="pickCandidate(item.测试编号)">
                选为分析依据
              </button>
            </div>
          </div>
          <p v-if="!candidates.候选.length" class="empty-hint">本孔暂无可用测试（须已核准且原始数据完整）</p>
        </div>
        <div class="candidate-group" v-if="candidates.不可用?.length">
          <h4>暂不可用</h4>
          <div v-for="item in candidates.不可用" :key="item.测试编号" class="candidate-card blocked"
               :data-testid="`candidate-blocked-${item.测试编号}`">
            <div class="candidate-head"><strong>{{ item.测试编号 }}</strong><span class="candidate-tag wait">{{ item.原因 }}</span></div>
          </div>
        </div>
        <div class="candidate-group" v-if="candidates.已失去资格?.length">
          <h4>已失去资格</h4>
          <div v-for="item in candidates.已失去资格" :key="item.测试编号" class="candidate-card lost"
               :data-testid="`candidate-lost-${item.测试编号}`">
            <div class="candidate-head">
              <strong>{{ item.测试编号 }}</strong>
              <span class="candidate-tag lost">{{ item.资格 }}</span>
              <span v-if="item.先前选择" class="candidate-tag prev">先前选择</span>
            </div>
            <div class="candidate-body"><span>{{ item.原因 }}</span></div>
          </div>
        </div>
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
            <button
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

    <div v-if="meta.key === 'bearing_capacity' && candidateReceipt" class="dashboard-section receipt-panel"
         data-testid="bearing-receipt">
      <h3>本次计算回执 — 办理号 {{ candidateReceipt.办理号 }}</h3>
      <div class="chain-stats">
        <span class="chain-item">状态：{{ candidateReceipt.状态 }}</span>
        <span class="chain-item">受理：{{ candidateReceipt.受理情况 || '—' }}</span>
        <span class="chain-item">实际采用：{{ candidateReceipt.实际采用测试 || '—' }}</span>
        <span class="chain-item">关联测试：{{ candidateReceipt.关联测试 || '—' }}</span>
      </div>
      <p v-if="candidateReceipt.挂起原因" class="error-text">
        挂起原因：{{ candidateReceipt.挂起原因 }}
      </p>
      <div v-if="candidateReceipt.恢复入口?.length" class="resume-list">
        <span class="chain-item">恢复入口：</span>
        <span v-for="entry in candidateReceipt.恢复入口" :key="entry" class="child-tag">{{ entry }}</span>
      </div>
      <div class="candidate-groups">
        <div class="candidate-group">
          <h4>实际可用资格</h4>
          <span v-for="item in candidateReceipt.候选" :key="item.测试编号" class="child-tag">{{ item.测试编号 }}</span>
          <span v-if="!candidateReceipt.候选?.length" class="empty-hint">无</span>
        </div>
        <div class="candidate-group">
          <h4>已失去的资格</h4>
          <span v-for="item in candidateReceipt.已失去资格" :key="item.测试编号" class="child-tag lost-tag">
            {{ item.测试编号 }}：{{ item.原因 }}
          </span>
          <span v-if="!candidateReceipt.已失去资格?.length" class="empty-hint">无</span>
        </div>
      </div>
      <div class="candidate-body" v-if="candidateReceipt.凭据?.length">
        <span v-for="cred in candidateReceipt.凭据" :key="cred.凭据编号" class="mono">
          {{ cred.凭据编号 }} / {{ cred.测试编号 }} / {{ cred.状态 }}{{ cred.限制 ? '（' + cred.限制 + '）' : '' }}
        </span>
      </div>
    </div>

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
        <div v-if="meta.key === 'in_situ_test'" class="detail-form">
          <h4>同孔补测登记</h4>
          <p class="empty-hint">退回只影响候选资格；补测登记后在本孔候选单里待核准。</p>
          <label v-for="field in supplementFields" :key="field" class="create-field">
            <span>{{ field }}</span>
            <input v-model="extraValues[field]" :data-testid="`supplement-${field}`" />
          </label>
          <button class="btn primary" type="button" data-testid="register-supplement"
                  @click="registerSupplement(selectedRow)">登记补测</button>
        </div>
        <div v-if="meta.key === 'bearing_capacity'" class="detail-form">
          <h4>提交本次计算结果</h4>
          <p class="empty-hint">同一个请求：只带凭据与实际采用的测试，不提供等待或换试验选项。</p>
          <label class="create-field">
            <span>实际采用测试</span>
            <input v-model="extraValues['实际采用测试']" data-testid="actual-test" placeholder="须为本孔已核准的测试" />
          </label>
          <label class="create-field">
            <span>承载力特征值</span>
            <input v-model="extraValues['承载力特征值']" data-testid="result-kpa" placeholder="kPa" />
          </label>
          <div class="page-actions">
            <button class="btn" type="button" data-testid="load-receipt" @click="openReceipt(selectedRow)">查看办理回执</button>
            <button class="btn primary" type="button" data-testid="submit-result"
                    @click="submitResult(selectedRow)">提交结果</button>
          </div>
        </div>
        <button class="btn" type="button" @click="selectedRow = null; rowCrossChain = null">关闭</button>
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

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { toRef } from 'vue'
import { useWorkbench } from '@/composables/useWorkbench'

const supplementFields = ['测试编号', '测试类型', '测试深度', '测试结果', '原始数据', '操作人']

const props = defineProps<{ moduleKey: string }>()
const moduleKeyRef = toRef(props, 'moduleKey')

const {
  meta, rows, total, errorMessage, filters, filterFields,
  showCreate, creating, createValues, showCrossFeatures,
  crossSummary, selectedRow, rowCrossChain,
  stats, statusSummary, boreholeProgress, stratumVisualData,
  testLinkageData, statusBadge,
  resetFilters, exportRows, openCreate, submitCreate,
  runAction, loadCrossSummary, rowClick, reload,
  candidates, candidateBorehole, candidateError, selectedCandidate, candidateReceipt,
  extraValues, loadCandidates, pickCandidate, openReceipt, registerSupplement, submitResult,
} = useWorkbench(moduleKeyRef)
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

.candidate-panel { background: #fffbeb; border-color: #fde68a; }
.candidate-toolbar { display: flex; align-items: flex-end; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.candidate-groups { display: flex; flex-direction: column; gap: 10px; }
.candidate-group h4 { margin: 4px 0; font-size: 13px; color: #374151; }
.candidate-card { padding: 8px 10px; border: 1px solid #e5e7eb; border-radius: 6px; background: #fff; margin-bottom: 6px; }
.candidate-card.picked { border-color: #16a34a; box-shadow: 0 0 0 1px #16a34a inset; }
.candidate-card.blocked { background: #f8fafc; }
.candidate-card.lost { background: #fef2f2; border-color: #fecaca; }
.candidate-head { display: flex; align-items: center; gap: 8px; }
.candidate-body { display: flex; flex-direction: column; gap: 2px; font-size: 12px; color: #4b5563; margin: 4px 0; }
.candidate-tag { padding: 1px 8px; border-radius: 10px; font-size: 11px; background: #e5e7eb; color: #374151; }
.candidate-tag.ok { background: #dcfce7; color: #166534; }
.candidate-tag.wait { background: #fef3c7; color: #92400e; }
.candidate-tag.lost { background: #fee2e2; color: #991b1b; }
.candidate-tag.prev { background: #dbeafe; color: #1e40af; }
.candidate-actions { display: flex; gap: 8px; }
.empty-hint { margin: 4px 0; font-size: 12px; color: #9ca3af; }
.mono { font-family: ui-monospace, SFMono-Regular, monospace; font-size: 12px; color: #374151; }
.receipt-panel { background: #eef2ff; border-color: #c7d2fe; }
.resume-list { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 6px 0; }
.lost-tag { background: #fee2e2; color: #991b1b; }
.detail-form { margin: 12px 0; padding: 10px; border: 1px dashed #cbd5e1; border-radius: 6px; }
.detail-form h4 { margin: 0 0 6px; font-size: 13px; }
.badge-active { color: #1e40af; font-weight: 600; }
.badge-progress { color: #047857; font-weight: 600; }
.badge-done { color: #6b7280; }
</style>
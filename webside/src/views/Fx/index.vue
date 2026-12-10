<template>
  <div class="fx-page" v-loading="loading">
    <el-row :gutter="16">
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="today-card">
          <div class="today-label">{{ t('fx.today') }}</div>
          <div class="today-rate pcr-mono" v-if="today">
            {{ RATE_UNIT }} <span class="unit">{{ t('currency.JPY_short') }}</span> =
            {{ formatRate(today.rate) }} <span class="unit">{{ t('currency.CNY_short') }}</span>
          </div>
          <div class="today-rate" v-else>—</div>
          <div class="today-date pcr-dim" v-if="today">
            {{ today.rate_date }} · {{ sourceLabel(today.source) }}
            <span v-if="today.stale">{{ t('fx.stale', { date: today.rate_date }) }}</span>
          </div>
          <p class="source-note pcr-dim">{{ t('fx.sourceNote') }}</p>
        </el-card>

        <el-card shadow="never" class="query-card">
          <template #header>{{ t('fx.query') }}</template>
          <div class="query-row">
            <el-date-picker v-model="queryDate" type="date" value-format="YYYY-MM-DD" :placeholder="t('fx.queryDate')" class="full"
              :editable="!isTouch" @change="doQuery" />
          </div>
          <div v-if="queryResult" class="query-result pcr-mono">
            {{ formatRate(queryResult.rate) }}
            <span class="pcr-dim">（{{ queryResult.rate_date }} · {{ sourceLabel(queryResult.source) }}<template v-if="queryResult.stale"> {{ t('fx.stale', { date: queryResult.rate_date }) }}</template>）</span>
          </div>
          <div v-else-if="queried" class="pcr-dim">{{ t('fx.noRate') }}</div>
        </el-card>
      </el-col>

      <el-col :xs="24" :md="16">
        <el-card shadow="never">
          <template #header>
            <div class="chart-head">
              <span>{{ t('fx.trend') }}</span>
              <el-button size="small" :icon="Refresh" :loading="refreshing" @click="backfill">{{ t('fx.refresh') }}</el-button>
            </div>
          </template>
          <EChart v-if="history.length" :option="trendOption" :height="isMobile ? '230px' : '300px'" />
          <el-empty v-else :description="t('common.noData')" :image-size="80" />
        </el-card>

        <el-card shadow="never" class="config-card">
          <template #header>{{ t('settings.tabFx') }}</template>
          <div class="cfg-row">
            <span>{{ t('fx.source') }}</span>
            <el-select v-model="config.source" class="cfg-select" @change="saveConfig">
              <el-option v-for="a in config.available" :key="a.key" :label="a.label" :value="a.key" />
            </el-select>
          </div>
          <!-- 开关这一行在手机上也保持左右排：开关本身只有 40px 宽，上下排时它孤零零
               挂在一整行的左边，看着像漏排了 -->
          <div class="cfg-row cfg-row--inline">
            <span>{{ t('fx.autoFetch') }}<br /><small class="pcr-dim">{{ t('fx.autoFetchHint') }}</small></span>
            <el-switch v-model="config.auto_fetch" @change="saveConfig" />
          </div>
          <div class="cfg-row cfg-row--inline">
            <span>
              {{ t('fx.schedule') }}<br />
              <small class="pcr-dim">{{ scheduleText }}</small>
              <small v-if="config.schedule.last_error" class="sched-error"><br />{{ t('fx.scheduleError', { msg: config.schedule.last_error }) }}</small>
            </span>
            <el-switch v-model="config.schedule.enabled" @change="saveConfig" />
          </div>
          <div class="cfg-row">
            <span>{{ t('fx.cachedRange') }}</span>
            <span class="pcr-dim pcr-mono">
              {{ t('fx.cachedCount', { n: config.cached_count }) }}
              <template v-if="config.cached_range?.min_date"> · {{ config.cached_range.min_date }} ~ {{ config.cached_range.max_date }}</template>
            </span>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 定时抓下来的中行牌价，永久保存。中行不公开历史，这张表就是唯一的记录 -->
    <el-card shadow="never" class="quotes-card">
      <template #header>
        <div class="quotes-head">
          <span>{{ t('fx.quotes') }} <small class="pcr-dim">{{ t('fx.quoteCount', { n: quoteTotal }) }}</small></span>
          <div class="quotes-tools">
            <el-date-picker v-model="quoteDate" type="date" value-format="YYYY-MM-DD" size="small" clearable
              :placeholder="t('fx.queryDate')" :editable="!isTouch" class="quotes-date" @change="reloadQuotes" />
            <el-button size="small" type="primary" :icon="Download" :loading="fetching" @click="fetchNow">{{ t('fx.fetchNow') }}</el-button>
          </div>
        </div>
      </template>

      <!-- 六列在手机上排不下，换成一条一块：同一批数据、同一个分页，只是另一种排法 -->
      <div v-if="isMobile" class="quote-list" v-loading="quotesLoading">
        <div v-for="q in quotes" :key="q.id" class="quote-item">
          <div class="quote-time pcr-mono">{{ q.published_at }}</div>
          <div class="quote-grid">
            <div v-for="c in QUOTE_COLS" :key="c" :class="{ 'is-live': c === liveCol }">
              <span class="pcr-dim">{{ t('fx.quoteCol.' + c) }}</span>
              <b class="pcr-mono">{{ q[c] == null ? '—' : formatRate(q[c]) }}</b>
            </div>
          </div>
        </div>
        <el-empty v-if="!quotes.length && !quotesLoading" :description="t('common.noData')" :image-size="60" />
      </div>
      <el-table v-else :data="quotes" v-loading="quotesLoading" size="small">
        <el-table-column :label="t('fx.publishedAt')" prop="published_at" min-width="160" />
        <el-table-column v-for="c in QUOTE_COLS" :key="c" :label="t('fx.quoteCol.' + c)" min-width="100" align="right"
          :class-name="c === liveCol ? 'is-live' : ''">
          <template #default="{ row }"><span class="pcr-mono">{{ row[c] == null ? '—' : formatRate(row[c]) }}</span></template>
        </el-table-column>
        <template #empty><span class="pcr-dim">{{ t('common.noData') }}</span></template>
      </el-table>

      <div v-if="quoteTotal > quotePageSize" class="pager">
        <el-pagination
          v-model:current-page="quotePage"
          :page-size="quotePageSize"
          :total="quoteTotal"
          :layout="isMobile ? 'prev, pager, next' : 'total, prev, pager, next'"
          :pager-count="isMobile ? 5 : 7"
          background
          @current-change="loadQuotes"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Download, Refresh } from '@element-plus/icons-vue'
import { fxApi } from '@/api'
import { ElMessage } from '@/utils/notify'
import { RATE_UNIT, formatRate } from '@/utils/format'
import { INK, tooltipStyle } from '@/utils/chartTheme.js'
import EChart from '@/components/EChart.vue'
import { useIsMobile, useIsTouch } from '@/composables/useIsMobile'

const { t } = useI18n()
const { isMobile } = useIsMobile()
const { isTouch } = useIsTouch()

const loading = ref(false)
const refreshing = ref(false)
const today = ref(null)
const history = ref([])
const config = ref({ source: '', auto_fetch: true, available: [], labels: {}, cached_count: 0, cached_range: null, schedule: { enabled: true } })

// 今天用中行、历史日期用欧洲央行（规则在后端 fx/service.py），所以每个数都要标出是谁给的
const sourceLabel = (key) => config.value.labels?.[key] || key

// 定时任务的状态一行字：开着时给「下次 / 上次」，关着时只说已停止
const shortTime = (v) => String(v).slice(5, 16)
const scheduleText = computed(() => {
  const sc = config.value.schedule || {}
  if (!sc.enabled) return t('fx.scheduleOff')
  const parts = []
  if (sc.next_run) parts.push(t('fx.scheduleNext', { time: shortTime(sc.next_run) }))
  if (sc.last_fetched) parts.push(t('fx.scheduleLast', { time: shortTime(sc.last_fetched) }))
  return parts.join(' · ') || t('fx.scheduleHint')
})

// fx_quotes 的五列，顺序同中行牌价页；当前选中的那一列高亮
const QUOTE_COLS = ['spot_buy', 'cash_buy', 'spot_sell', 'cash_sell', 'mid']
const liveCol = computed(() => String(config.value.source || '').replace(/^boc_/, ''))
const quotes = ref([])
const quoteTotal = ref(0)
const quotePage = ref(1)
const quotePageSize = 24
const quoteDate = ref(null)
const quotesLoading = ref(false)
const fetching = ref(false)

async function loadQuotes() {
  quotesLoading.value = true
  try {
    const res = await fxApi.quotes({ page: quotePage.value, page_size: quotePageSize, date: quoteDate.value || undefined })
    quotes.value = res.items
    quoteTotal.value = res.total
  } catch { /* 拦截器已提示 */ } finally {
    quotesLoading.value = false
  }
}

function reloadQuotes() {
  quotePage.value = 1
  loadQuotes()
}

async function fetchNow() {
  fetching.value = true
  try {
    const res = await fxApi.fetchQuote()
    config.value.schedule = res.schedule
    ElMessage.success(t(res.inserted ? 'fx.fetchDone' : 'fx.fetchSame', { time: res.published_at }))
    await loadQuotes()
  } catch { /* 拦截器已提示 */ } finally {
    fetching.value = false
  }
}

const queryDate = ref(null)
const queryResult = ref(null)
const queried = ref(false)

// 文字色、轴标签色、提示框底色都显式给全，不靠 echarts 自带的 'dark' 主题——
// EChart.vue 按需引入之后已经不挂那个主题了（理由见 utils/chartTheme.js 的开头）。
// 少给一项的表现是深色卡片上出现一个白底提示框、或者一排几乎看不见的灰色刻度。
const trendOption = computed(() => ({
  backgroundColor: 'transparent',
  textStyle: { color: INK.primary },
  tooltip: { trigger: 'axis', ...tooltipStyle, valueFormatter: (v) => formatRate(v) },
  grid: { left: 8, right: 12, bottom: 8, top: 20, containLabel: true },
  xAxis: {
    type: 'category',
    data: history.value.map((h) => h.date),
    axisLine: { lineStyle: { color: INK.axis } },
    // 刻度只写月-日：九十天都在一年左右之内，带上年份的十个字符在手机上一屏只放得下
    // 三四个刻度。提示框里仍是完整日期（取的是类目原值，不经这个 formatter）。
    axisLabel: { color: INK.muted, fontSize: 11, formatter: (v) => String(v).slice(5) }
  },
  yAxis: {
    type: 'value',
    scale: true,
    axisLine: { show: false },
    splitLine: { lineStyle: { color: INK.grid } },
    axisLabel: { color: INK.muted, fontSize: 11, formatter: (v) => v.toFixed(4) }
  },
  series: [{
    type: 'line', smooth: true, showSymbol: false,
    data: history.value.map((h) => h.rate),
    itemStyle: { color: '#5b8cff' },
    lineStyle: { width: 2 },
    areaStyle: { color: 'rgba(91,140,255,0.12)' }
  }]
}))

async function loadAll() {
  loading.value = true
  try {
    const end = new Date()
    const start = new Date()
    start.setDate(start.getDate() - 90)
    const fmt = (d) => d.toISOString().slice(0, 10)
    const [tRate, hist, cfg] = await Promise.all([
      fxApi.rate({}).catch(() => null),
      fxApi.history({ start: fmt(start), end: fmt(end) }),
      fxApi.getConfig()
    ])
    today.value = tRate
    history.value = hist.items
    config.value = cfg
  } finally {
    loading.value = false
  }
}

async function backfill() {
  refreshing.value = true
  try {
    const res = await fxApi.refresh({ days: 90 })
    ElMessage.success(t('fx.refreshDone', { n: res.cached }))
    await loadAll()
  } catch { /* 拦截器已提示 */ } finally {
    refreshing.value = false
  }
}

async function doQuery() {
  queried.value = true
  if (!queryDate.value) { queryResult.value = null; return }
  try {
    queryResult.value = await fxApi.rate({ date: queryDate.value })
  } catch {
    queryResult.value = null
  }
}

async function saveConfig() {
  try {
    config.value = await fxApi.setConfig({
      source: config.value.source,
      auto_fetch: config.value.auto_fetch,
      schedule: config.value.schedule.enabled
    })
    ElMessage.success(t('common.saved'))
  } catch { /* 拦截器已提示 */ }
}

onMounted(() => { loadAll(); loadQuotes() })
</script>

<style scoped>
.today-card { margin-bottom: 16px; text-align: center; padding: 8px 0; }
.today-label { color: #8a94a6; font-size: 13px; margin-bottom: 10px; }
.today-rate { font-size: 26px; color: #e6edf7; font-weight: 600; }
.today-rate .unit { font-size: 14px; color: #8a94a6; font-weight: 400; }
.today-date { font-size: 12px; margin-top: 8px; }
.source-note { font-size: 12px; margin-top: 14px; line-height: 1.6; padding: 0 12px; }
.query-card :deep(.el-card__body) { padding-top: 12px; }
.query-row { margin-bottom: 10px; }
.full { width: 100% !important; }
.query-result { font-size: 18px; color: #e6edf7; }
.chart-head { display: flex; justify-content: space-between; align-items: center; }
.config-card { margin-top: 16px; }
.cfg-row { display: flex; justify-content: space-between; align-items: center; padding: 10px 0; border-bottom: 1px solid #1c2740; }
.cfg-row:last-child { border-bottom: none; }
.cfg-row > span { color: #c7d0de; font-size: 14px; }
.cfg-select { width: 220px !important; }
.sched-error { color: var(--el-color-danger); }
.quotes-card { margin-top: 16px; }
.quotes-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.quotes-tools { display: flex; gap: 8px; align-items: center; }
.quotes-date { width: 150px !important; }
.quotes-card :deep(td.is-live), .quotes-card :deep(th.is-live) { color: #5b8cff; }
.pager { display: flex; justify-content: flex-end; margin-top: 12px; }
.quote-item { padding: 10px 0; border-bottom: 1px solid #1c2740; }
.quote-item:last-child { border-bottom: none; }
.quote-time { font-size: 13px; color: #c7d0de; margin-bottom: 6px; }
.quote-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px 10px; font-size: 12px; }
.quote-grid > div { display: flex; flex-direction: column; }
.quote-grid b { font-size: 14px; font-weight: 500; color: #e6edf7; }
.quote-grid .is-live b { color: #5b8cff; }

/* iPad 横屏（≥992 左右分栏）左列只有 250～300px，26px 的「100 日元 = 4.3210 人民币」
   会在等号处折行，看着像两个数 */
@media (min-width: 769px) and (max-width: 1200px) {
  .today-rate { font-size: 22px; }
}
@media (hover: none) {
  .chart-head :deep(.el-button) { min-height: 34px; padding: 8px 12px; }
}

@media (max-width: 768px) {
  .cfg-row.cfg-row--inline { flex-direction: row; align-items: center; }
  /* 「说明文字 —— 控件」两边拉开的排法要有富余宽度才成立。360px 的屏上，
     定宽 220px 的下拉会把左边那句带副标题的说明挤成每行两三个字。窄屏改成上下排：
     说明占满一行，控件自己占满下一行，顺带也把下拉的点击热区撑到整行宽。 */
  .cfg-row { flex-direction: column; align-items: stretch; gap: 8px; }
  .cfg-select { width: 100% !important; }
  /* 缓存区间那行是纯文本，撑满一行反而该贴左读，不用跟着控件走 */
  .cfg-row > span:last-child { text-align: left; }
  /* 「100 日元 = 4.3210 人民币」连币种一共十来个字符，26px 下在窄屏上会折行，
     折行之后等号两边各占一行，看着像两个数 */
  .today-rate { font-size: 21px; }
  .source-note { padding: 0; }
  .quotes-tools { width: 100%; }
  .quotes-date { flex: 1; width: auto !important; }
  .pager { justify-content: center; }
}
</style>

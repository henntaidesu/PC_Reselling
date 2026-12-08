<template>
  <!-- 品牌型号：按部件类型分的品牌 / 型号字典，录入显卡和整机部件时只能从这里选。
       型号上填预计售价，旁边对着「手上还有几件没卖」现算预计收入 / 预计利润——
       填价的时候就能看到这个价意味着什么，不用跑去库存列表里一件件对 -->
  <div class="catalog-page">
    <h2 class="page-title">{{ t('catalog.title') }}</h2>
    <p class="pcr-dim intro">{{ t('catalog.intro') }}</p>

    <!-- el-tabs 只当标签条用：两块内容都按 active 取当前类型，切类型不重新挂载 -->
    <div class="tabs-row">
      <el-tabs v-model="active" class="catalog-tabs pcr-touch-tabs">
        <el-tab-pane v-for="c in categories" :key="c" :name="c">
          <template #label>
            {{ t('partType.' + c) }}<span class="pcr-dim tab-count pcr-mono">{{ meta.modelsOf(c).length }}</span>
          </template>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-row :gutter="16">
      <!-- ── 品牌 ─────────────────────────────────────────────────────── -->
      <el-col :xs="24" :md="7">
        <el-card shadow="never" class="pane-card">
          <template #header>
            {{ t('catalog.brands') }}<span class="pcr-dim head-count">{{ brands.length }}</span>
          </template>
          <div class="add-row">
            <el-input v-model="newBrand" maxlength="64" :placeholder="t('catalog.newBrand')" @keyup.enter="addBrand" />
            <el-button type="primary" :icon="Plus" :loading="adding.brand" @click="addBrand" />
          </div>
          <div class="brand-list">
            <div v-for="b in brands" :key="b.id" class="brand-item">
              <span>{{ b.name }}</span>
              <el-button size="small" text type="danger" :icon="Delete" @click="removeBrand(b)" />
            </div>
            <div v-if="!brands.length" class="pcr-dim empty">{{ t('common.noData') }}</div>
          </div>
        </el-card>
      </el-col>

      <!-- ── 型号 + 预计售价 ──────────────────────────────────────────── -->
      <el-col :xs="24" :md="17">
        <el-card shadow="never" class="pane-card">
          <template #header>
            {{ t('catalog.models') }}<span class="pcr-dim head-count">{{ models.length }}</span>
          </template>
          <div class="add-row">
            <el-input v-model="newModel.name" maxlength="128" :placeholder="t('catalog.newModel')" @keyup.enter="addModel" />
            <el-input-number v-if="priced" v-model="newModel.price" :min="0" :precision="2" :controls="false" inputmode="decimal"
              :placeholder="t('catalog.pricePlaceholder')" class="add-price" @keyup.enter="addModel" />
            <el-button type="primary" :icon="Plus" :loading="adding.model" @click="addModel" />
          </div>

          <!-- 宽屏：表格。窄屏换成一张张小卡片，同一批行、同一个改价处理（理由同库存列表） -->
          <el-table v-if="!isMobile" :data="rows" size="small" v-loading="stockLoading">
            <el-table-column :label="t('catalog.modelName')" prop="name" min-width="160" />
            <el-table-column v-if="priced" :label="t('catalog.expectedPrice')" width="150">
              <template #default="{ row }">
                <el-input-number :model-value="row.expected_price" :min="0" :precision="2" :controls="false"
                  inputmode="decimal" size="small" class="price-input" @change="(v) => savePrice(row, v)" />
              </template>
            </el-table-column>
            <el-table-column :label="t('catalog.stock')" min-width="120">
              <template #default="{ row }">
                <span v-if="!row.cards && !row.parts" class="pcr-dim">—</span>
                <span v-else class="stock">
                  <span v-if="row.cards">{{ t('catalog.stockCards', { n: row.cards }) }}</span>
                  <span v-if="row.parts">{{ t('catalog.stockParts', { n: row.parts }) }}</span>
                </span>
              </template>
            </el-table-column>
            <el-table-column v-if="priced" :label="t('catalog.expectedRevenue')" width="130" align="right">
              <template #default="{ row }"><span class="pcr-mono">{{ cny(row.revenue) }}</span></template>
            </el-table-column>
            <el-table-column v-if="active === 'gpu'" width="140" align="right">
              <template #header>
                <el-tooltip :content="t('catalog.cardsProfitHint')">
                  <span class="th-hint">{{ t('catalog.cardsProfit') }}</span>
                </el-tooltip>
              </template>
              <template #default="{ row }">
                <span class="pcr-mono" :class="profitClass(row.cardsProfit)">{{ cny(row.cardsProfit) }}</span>
              </template>
            </el-table-column>
            <el-table-column width="56">
              <template #default="{ row }">
                <el-button size="small" text type="danger" :icon="Delete" @click="removeModel(row)" />
              </template>
            </el-table-column>
            <template #empty><span class="pcr-dim">{{ t('common.noData') }}</span></template>
          </el-table>

          <div v-else class="model-cards" v-loading="stockLoading">
            <div v-for="row in rows" :key="row.id" class="model-card">
              <div class="model-card__head">
                <b>{{ row.name }}</b>
                <el-button size="small" text type="danger" :icon="Delete" @click="removeModel(row)" />
              </div>
              <el-input-number v-if="priced" :model-value="row.expected_price" :min="0" :precision="2" :controls="false"
                inputmode="decimal" :placeholder="t('catalog.pricePlaceholder')" class="price-input"
                @change="(v) => savePrice(row, v)" />
              <div class="model-card__meta pcr-dim">
                <span v-if="row.cards">{{ t('catalog.stockCards', { n: row.cards }) }}</span>
                <span v-if="row.parts">{{ t('catalog.stockParts', { n: row.parts }) }}</span>
                <span v-if="priced">{{ t('catalog.expectedRevenue') }} <b class="pcr-mono">{{ cny(row.revenue) }}</b></span>
                <span v-if="active === 'gpu'">{{ t('catalog.cardsProfit') }}
                  <b class="pcr-mono" :class="profitClass(row.cardsProfit)">{{ cny(row.cardsProfit) }}</b></span>
              </div>
            </div>
            <div v-if="!rows.length" class="pcr-dim empty">{{ t('common.noData') }}</div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { Delete, Plus } from '@element-plus/icons-vue'
import { optionsApi } from '@/api'
import { useMetaStore } from '@/stores/meta'
import { useIsMobile } from '@/composables/useIsMobile'
import { ElMessage } from '@/utils/notify'
import { cny, profitClass } from '@/utils/format'

const { t } = useI18n()
const meta = useMetaStore()
const route = useRoute()
const router = useRouter()
const { isMobile } = useIsMobile()

// 类型清单由后端下发（schema.CATALOG_CATEGORIES），还没拉到时先给显卡，免得标签条空着闪一下
const categories = computed(() => meta.enums.catalog_categories?.length ? meta.enums.catalog_categories : ['gpu'])
// 停在哪个类型记在 URL 上，刷新还在同一类
const active = ref(route.query.type || 'gpu')

// 这一类估不估预计售价（后端 schema.PRICED_CATEGORIES，目前只有显卡）。不估的类型只是品牌 /
// 型号清单，预计售价、预计收入这几列不摆——填了也不会被读
const priced = computed(() => (meta.enums.priced_categories || []).includes(active.value))
const brands = computed(() => meta.brandsOf(active.value))
const models = computed(() => meta.modelsOf(active.value))

// ---- 在库与预计 ----
// 后端只给件数与单卡成本合计（按小写型号名），金额在这里按当前价现算：改价时边敲边变，
// 不必每改一次就请求一次
const stock = ref({})
const stockLoading = ref(false)
async function loadStock() {
  const category = active.value
  stockLoading.value = true
  try {
    const res = await optionsApi.modelStock(category)
    if (category === active.value) stock.value = res.items || {}
  } finally {
    stockLoading.value = false
  }
}

const rows = computed(() => models.value.map((m) => {
  const s = stock.value[m.name.trim().toLowerCase()] || { cards: 0, parts: 0, cards_cost_cny: 0 }
  const price = m.expected_price
  const total = s.cards + s.parts
  // 没填价、或者手上一件都没有，就没有可估的东西；单卡成本缺汇率时利润给「—」（缺一项不当零）
  const revenue = price === null || !total ? null : price * total
  const cardsProfit = price === null || !s.cards || s.cards_cost_cny === null
    ? null : price * s.cards - s.cards_cost_cny
  return { ...m, cards: s.cards, parts: s.parts, revenue, cardsProfit }
}))

watch(active, (v) => {
  router.replace({ query: { ...route.query, type: v } })
  loadStock()
})

onMounted(async () => {
  await meta.ensure()
  if (!categories.value.includes(active.value)) active.value = 'gpu'
  loadStock()
})

// ---- 增删 ----
const newBrand = ref('')
const newModel = reactive({ name: '', price: null })
const adding = reactive({ brand: false, model: false })

async function addBrand() {
  const name = newBrand.value.trim()
  if (!name) return
  adding.brand = true
  try {
    await optionsApi.createBrand({ name, category: active.value })
    newBrand.value = ''
    await meta.reloadBrands()
  } finally {
    adding.brand = false
  }
}

async function addModel() {
  const name = newModel.name.trim()
  if (!name) return
  adding.model = true
  try {
    await optionsApi.createModel({
      name, category: active.value, expected_price: priced.value ? newModel.price ?? null : null
    })
    newModel.name = ''
    newModel.price = null
    await meta.reloadModels()
  } finally {
    adding.model = false
  }
}

// 删只删字典：已经录进货里的名字原样留着，只是以后选不到（后端 src/catalog.py）
async function confirmRemove(name) {
  try {
    await ElMessageBox.confirm(t('catalog.removeConfirm', { name }), t('common.delete'), { type: 'warning' })
    return true
  } catch { return false }
}
async function removeBrand(b) {
  if (!(await confirmRemove(b.name))) return
  await optionsApi.removeBrand(b.id)
  await meta.reloadBrands()
}
async function removeModel(m) {
  if (!(await confirmRemove(m.name))) return
  await optionsApi.removeModel(m.id)
  await meta.reloadModels()
}

// 改价：存完把返回值贴回 meta 里那一行，详情页的下拉与预计提示跟着就是新价，不必整份重拉
async function savePrice(row, value) {
  const price = value === undefined || value === null || value === '' ? null : Number(value)
  if (price === row.expected_price) return
  const res = await optionsApi.updateModelPrice(row.id, price)
  const target = meta.models.find((m) => m.id === row.id)
  if (target) target.expected_price = res.expected_price
  ElMessage.success(t('catalog.priceSaved'))
}
</script>

<style scoped>
.page-title { font-size: 20px; margin-bottom: 6px; }
.intro { font-size: 13px; line-height: 1.7; margin: 0 0 14px; max-width: 900px; }

.tabs-row { margin-bottom: 16px; }
.catalog-tabs :deep(.el-tabs__content) { display: none; }
.catalog-tabs :deep(.el-tabs__header) { margin-bottom: 0; }
.catalog-tabs :deep(.el-tabs__nav-wrap::after) { background-color: var(--pcr-border); }
.tab-count { font-size: 11px; margin-left: 5px; }

.pane-card { margin-bottom: 16px; }
.head-count { font-size: 12px; font-weight: 400; margin-left: 6px; }
.add-row { display: flex; gap: 8px; margin-bottom: 14px; }
.add-price { width: 170px; flex: 0 0 auto; }
.add-price :deep(.el-input__inner) { text-align: left; }

.brand-list { max-height: 560px; overflow-y: auto; }
.brand-item {
  display: flex; align-items: center; justify-content: space-between;
  padding: 4px 4px 4px 10px; border-bottom: 1px solid #1c2740; font-size: 13px; color: #e6edf7;
}
.empty { padding: 16px 0; text-align: center; font-size: 13px; }

.price-input { width: 100%; }
.price-input :deep(.el-input__inner) { text-align: left; }
.stock { display: inline-flex; gap: 10px; }
.th-hint { border-bottom: 1px dashed #5b667a; cursor: help; }

.model-cards { display: flex; flex-direction: column; gap: 10px; min-height: 60px; }
.model-card { border: 1px solid var(--pcr-border); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.model-card__head { display: flex; align-items: center; justify-content: space-between; color: #e6edf7; }
.model-card__meta { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; }
.model-card__meta b { color: #e6edf7; font-weight: 500; }

@media (hover: none) {
  .add-row .el-button { min-width: 48px; }
}

@media (max-width: 768px) {
  .add-row { flex-wrap: wrap; }
  .add-row .el-input { flex: 1 1 100%; }
  .add-price { flex: 1 1 0; width: auto; }
}
</style>

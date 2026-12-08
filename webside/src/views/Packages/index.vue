<template>
  <!-- 包裹打包：列表只摆编号、单号、价值、回款没有；装了哪几张卡、其他物品、回款按钮都在编辑弹窗里。
       列表上没有删除——包裹是打过的包的记录，不在页面上删 -->
  <div class="packages-page" v-loading="loading">
    <div class="page-head">
      <el-radio-group v-model="filter" class="filter">
        <el-radio-button value="all">{{ t('common.all') }} <span class="count">{{ packages.length }}</span></el-radio-button>
        <el-radio-button value="unpaid">{{ t('package.paidBackNo') }} <span class="count">{{ unpaidCount }}</span></el-radio-button>
        <el-radio-button value="paid">{{ t('package.paidBackYes') }} <span class="count">{{ packages.length - unpaidCount }}</span></el-radio-button>
      </el-radio-group>
      <el-button type="primary" :icon="Plus" @click="openEditor()">{{ t('package.add') }}</el-button>
    </div>

    <el-card shadow="never">
      <!-- 窄屏换卡片列表：同一批行、同一组处理函数，不持有自己的状态（理由同库存列表） -->
      <div v-if="isMobile" class="p-list">
        <div v-for="row in shown" :key="row.id" class="p-item">
          <div class="p-head">
            <b class="pcr-mono">{{ row.package_no }}</b>
            <span v-if="row.pack_date" class="pcr-mono pcr-dim">{{ row.pack_date }}</span>
            <el-tag size="small" class="p-paid" :type="row.paid_back ? 'success' : 'info'" :effect="row.paid_back ? 'dark' : 'plain'">
              {{ row.paid_back ? t('package.paidBackYes') : t('package.paidBackNo') }}
            </el-tag>
          </div>
          <div class="p-line">
            <span class="pcr-dim">{{ t('package.trackingNo') }}</span>
            <span v-if="row.tracking_no" class="pcr-mono">{{ row.tracking_no }}</span>
            <span v-else class="pcr-dim">—</span>
          </div>
          <div class="p-line">
            <span class="pcr-dim">{{ t('package.value') }}</span>
            <span class="pcr-mono" :class="{ 'pcr-dim': row.value_cny == null }"
              :title="row.value_cny == null ? t('package.valueFromCards') : ''">{{ cny(shownValue(row)) }}</span>
          </div>
          <div class="p-actions">
            <el-button size="small" :icon="EditPen" @click="openEditor(row)">{{ t('common.edit') }}</el-button>
          </div>
        </div>
      </div>

      <el-table v-else :data="shown" class="pcr-table" size="small" empty-text=" ">
        <el-table-column :label="t('package.packageNo')" width="150">
          <template #default="{ row }">
            <div class="pcr-mono">{{ row.package_no }}</div>
            <div v-if="row.pack_date" class="pcr-mono pcr-dim sub">{{ row.pack_date }}</div>
          </template>
        </el-table-column>
        <el-table-column :label="t('package.trackingNo')" min-width="160">
          <template #default="{ row }">
            <span v-if="row.tracking_no" class="pcr-mono">{{ row.tracking_no }}</span>
            <span v-else class="pcr-dim">{{ t('package.trackingNone') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('package.value')" align="right" width="130">
          <template #default="{ row }">
            <!-- 没存价值的（价值框是后来才有的）按里面的卡合计显示，灰字区分 -->
            <span class="pcr-mono" :class="{ 'pcr-dim': row.value_cny == null }"
              :title="row.value_cny == null ? t('package.valueFromCards') : ''">{{ cny(shownValue(row)) }}</span>
          </template>
        </el-table-column>
        <!-- 回款只在编辑弹窗里改（那里是按钮），列表上只读 -->
        <el-table-column :label="t('package.paidBack')" width="100" align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="row.paid_back ? 'success' : 'info'" :effect="row.paid_back ? 'dark' : 'plain'">
              {{ row.paid_back ? t('package.paidBackYes') : t('package.paidBackNo') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.actions')" width="100" align="center">
          <template #default="{ row }">
            <el-button size="small" :icon="EditPen" @click="openEditor(row)">{{ t('common.edit') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!shown.length" :description="t('package.empty')" :image-size="60" />
    </el-card>

    <!-- 新建 / 编辑 -->
    <el-dialog v-model="editorVisible" :title="form.id ? t('package.edit') : t('package.add')" width="720px">
      <el-form :model="form" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="8">
            <el-form-item :label="t('package.packageNo')">
              <el-input v-model="form.package_no" maxlength="32" :placeholder="t('package.packageNoHint')"
                autocapitalize="off" autocorrect="off" spellcheck="false" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item :label="t('package.packDate')">
              <el-date-picker v-model="form.pack_date" type="date" value-format="YYYY-MM-DD" class="full"
                :editable="!isTouch" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item :label="t('package.paidBack')">
              <el-button class="full" :type="form.paid_back ? 'success' : 'primary'" :plain="!form.paid_back"
                :icon="form.paid_back ? Check : null" @click="form.paid_back = !form.paid_back">
                {{ form.paid_back ? t('package.paidBackYes') : t('package.paidBack') }}
              </el-button>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="t('package.trackingNo')">
          <el-input v-model="form.tracking_no" maxlength="64" clearable
            autocapitalize="off" autocorrect="off" spellcheck="false" />
        </el-form-item>

        <!-- 显卡：已装的卡一张一行（左图右文），在卡片上移除；最下面那张虚线卡片点开选卡窗口 -->
        <el-form-item>
          <template #label>
            {{ t('package.cards') }}<span v-if="selectedCards.length" class="pcr-dim head-count">{{ selectedCards.length }}</span>
          </template>
          <div class="tile-list">
            <div v-for="c in selectedCards" :key="c.id" class="tile">
              <div class="tile-cover">
                <img v-if="c.cover" :src="thumb(c.cover)" alt="" loading="lazy" />
                <el-icon v-else class="cover-empty"><Picture /></el-icon>
              </div>
              <div class="tile-body">
                <div class="tile-name">{{ cardName(c) || t('card.noModel') }}</div>
                <div class="tile-sub">
                  <span class="pcr-mono pcr-dim">{{ c.mgmt_no }}</span>
                  <StatusTag :status="c.status" />
                </div>
              </div>
              <div class="tile-value">
                <b class="pcr-mono">{{ cny(c.value) }}</b>
                <span class="pcr-dim sub">{{ valueKindText(c) }}</span>
              </div>
              <el-button class="tile-remove" text circle :icon="Close" @click="removeCard(c.id)" />
            </div>
            <div class="tile tile--add" @click="openPicker">
              <div class="tile-cover tile-cover--add"><el-icon><Plus /></el-icon></div>
              <div class="tile-body">
                <div class="tile-name">{{ t('package.addCard') }}</div>
                <div class="tile-sub pcr-dim">{{ selectedCards.length ? '' : t('package.noCards') }}</div>
              </div>
            </div>
          </div>
        </el-form-item>

        <!-- 选卡时自动填入合计，之后可以手改（报关、保价填的往往不是卖价）；改过了想回到合计就点「重新合计」 -->
        <el-form-item :label="t('package.value') + '（' + t('currency.CNY_short') + '）'">
          <el-input-number v-model="form.value_cny" :min="0" :precision="2" :controls="false" inputmode="decimal" class="full" />
          <div v-if="valueSum.count" class="value-hint pcr-dim">
            <span v-if="valueSum.actual">{{ t('package.valueActual') }} {{ cny(valueSum.actual) }}</span>
            <span v-if="valueSum.expected">{{ t('package.valueExpected') }} {{ cny(valueSum.expected) }}</span>
            <span v-if="valueSum.missing" class="value-missing">{{ t('package.valueMissing', { n: valueSum.missing }) }}</span>
            <el-button link type="primary" size="small" @click="fillValue">{{ t('package.valueRecalc') }}</el-button>
          </div>
        </el-form-item>
        <el-form-item :label="t('package.contents')">
          <el-input v-model="form.contents" type="textarea" :rows="2" maxlength="1000"
            :placeholder="t('package.contentsPlaceholder')" />
        </el-form-item>
        <el-form-item :label="t('card.note')">
          <el-input v-model="form.note" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editorVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="save">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 选卡窗口：候选同样画成左图右文的横向卡片，点一张就装进包裹并从这里消失，可以连着点几张 -->
    <el-dialog v-model="pickerVisible" :title="t('package.addCard')" width="560px" append-to-body>
      <div v-loading="candidatesLoading" class="tile-list picker-list">
        <div v-for="c in pickable" :key="c.id" class="tile tile--pick" @click="addCard(c.id)">
          <div class="tile-cover">
            <img v-if="c.cover" :src="thumb(c.cover)" alt="" loading="lazy" />
            <el-icon v-else class="cover-empty"><Picture /></el-icon>
          </div>
          <div class="tile-body">
            <div class="tile-name">{{ cardName(c) || t('card.noModel') }}</div>
            <div class="tile-sub">
              <span class="pcr-mono pcr-dim">{{ c.mgmt_no }}</span>
              <StatusTag :status="c.status" />
            </div>
          </div>
          <div class="tile-value">
            <b class="pcr-mono">{{ cny(c.value) }}</b>
            <span class="pcr-dim sub">{{ valueKindText(c) }}</span>
          </div>
        </div>
        <el-empty v-if="!candidatesLoading && !pickable.length" :description="t('package.noCandidates')" :image-size="60" />
      </div>
      <template #footer>
        <el-button type="primary" @click="pickerVisible = false">{{ t('common.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Check, Close, EditPen, Picture, Plus } from '@element-plus/icons-vue'
import { packagesApi } from '@/api'
import { ElMessage } from '@/utils/notify'
import { cny, todayIso } from '@/utils/format'
import StatusTag from '@/components/StatusTag.vue'
import { useIsMobile, useIsTouch } from '@/composables/useIsMobile'

const { t } = useI18n()
const { isMobile } = useIsMobile()
const { isTouch } = useIsTouch()

const loading = ref(false)
const packages = ref([])
const filter = ref('all')

const unpaidCount = computed(() => packages.value.filter((p) => !p.paid_back).length)
const shown = computed(() => {
  if (filter.value === 'all') return packages.value
  const want = filter.value === 'paid'
  return packages.value.filter((p) => p.paid_back === want)
})

const cardName = (c) => [c.brand, c.model].filter(Boolean).join(' ')
const valueKindText = (c) => (c.value == null ? t('package.valueNone')
  : t(c.value_kind === 'actual' ? 'package.valueActual' : 'package.valueExpected'))
// 图床按 w 参数出缩略图，卡片上的缩略图 72px 宽，取两倍给高分屏
const thumb = (url) => url + (url.includes('?') ? '&' : '?') + 'w=160'

// 卡上能查到的价值合计；一张都查不到时是 null（显示「—」），不当 0
function cardsValue(cards) {
  const known = cards.filter((c) => c.value != null)
  return known.length ? Math.round(known.reduce((s, c) => s + c.value, 0) * 100) / 100 : null
}
// 列表上的价值：存了就用存的（可能是手改过的报关价），没存的按卡合计
const shownValue = (row) => row.value_cny ?? cardsValue(row.cards)

async function reload() {
  loading.value = true
  try {
    packages.value = (await packagesApi.list()).items || []
  } finally {
    loading.value = false
  }
}

// 存完用响应替换那一行，不必整表重拉
function replaceRow(row) {
  const i = packages.value.findIndex((p) => p.id === row.id)
  if (i >= 0) packages.value.splice(i, 1, row)
  else packages.value.unshift(row)
}

// ── 新建 / 编辑 ──
const editorVisible = ref(false)
const saving = ref(false)
const form = reactive({ id: null, package_no: '', tracking_no: '', pack_date: null, value_cny: null, card_ids: [], contents: '', paid_back: false, note: '' })
// 正在编辑的包裹里已经装着的卡。候选默认滤掉已打款 / 自用的卡，它们得并回来，
// 不然卡片上画不出来
const currentCards = ref([])

const candidates = ref([])
const candidatesLoading = ref(false)
const pickerVisible = ref(false)

const known = computed(() => {
  const map = new Map(currentCards.value.map((c) => [c.id, c]))
  for (const c of candidates.value) map.set(c.id, c)
  return map
})
const selectedCards = computed(() => form.card_ids.map((id) => known.value.get(id)).filter(Boolean))
// 下拉里只列还没装进来的
const pickable = computed(() => candidates.value.filter((c) => !form.card_ids.includes(c.id)))

// 每次打开都重拉候选：弹窗开着的这段时间里，别的包裹可能刚装走了几张
function openPicker() {
  pickerVisible.value = true
  loadCandidates()
}

// 加卡 / 移卡都跟着重算价值：价值框就是为「装了什么」服务的
function addCard(id) {
  if (id != null && !form.card_ids.includes(id)) form.card_ids.push(id)
  fillValue()
}
function removeCard(id) {
  form.card_ids = form.card_ids.filter((x) => x !== id)
  fillValue()
}

// 已选的卡按实际 / 预计分开合计。查不到价值的卡不当 0 悄悄算进去，单独报出张数
const valueSum = computed(() => {
  const sum = { actual: 0, expected: 0, missing: 0, count: selectedCards.value.length }
  for (const c of selectedCards.value) {
    if (c.value == null) sum.missing += 1
    else sum[c.value_kind] += c.value
  }
  return sum
})

function fillValue() {
  form.value_cny = cardsValue(selectedCards.value)
}

// 已经装进别的包裹的卡后端不给；带上 package_id，正在编辑的这个包裹里的卡不算「别的」
async function loadCandidates() {
  candidatesLoading.value = true
  try {
    candidates.value = (await packagesApi.candidates(form.id ? { package_id: form.id } : {})).items || []
  } finally {
    candidatesLoading.value = false
  }
}

async function openEditor(row = null) {
  Object.assign(form, {
    id: row?.id ?? null,
    package_no: row?.package_no ?? '',
    tracking_no: row?.tracking_no ?? '',
    pack_date: row?.pack_date ?? todayIso(),
    value_cny: row?.value_cny ?? null,
    card_ids: (row?.cards || []).map((c) => c.id),
    contents: row?.contents ?? '',
    paid_back: row?.paid_back ?? false,
    note: row?.note ?? ''
  })
  currentCards.value = row?.cards || []
  // 价值框出现之前建的包裹没存价值，打开时先按卡合计填上
  if (row && row.value_cny == null) fillValue()
  editorVisible.value = true
  loadCandidates()
  // 新建时预填下一个编号，只是预览；保存那一刻后端会再确认（清空也行，后端照样编号）
  if (!row) {
    try {
      const { package_no } = await packagesApi.nextNo()
      if (!form.id && !form.package_no) form.package_no = package_no
    } catch { /* 拿不到就留空，后端保存时编号 */ }
  }
}

async function save() {
  const payload = {
    package_no: form.package_no,
    tracking_no: form.tracking_no,
    pack_date: form.pack_date,
    value_cny: form.value_cny ?? null,
    card_ids: form.card_ids,
    contents: form.contents,
    paid_back: form.paid_back,
    note: form.note
  }
  saving.value = true
  try {
    const row = form.id ? await packagesApi.update(form.id, payload) : await packagesApi.create(payload)
    replaceRow(row)
    editorVisible.value = false
    ElMessage.success(t('common.saved'))
  } catch { /* 拦截器已提示 */ } finally {
    saving.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.page-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.count { font-size: 11px; opacity: 0.7; margin-left: 2px; }
.sub { font-size: 11px; }
.full { width: 100% !important; }
.head-count { font-size: 12px; font-weight: 400; margin-left: 6px; }

/* ── 弹窗：选卡 ── */

/* 已装的卡：一张一行的横向卡片（左缩略图、中间名称编号状态、右边价值），样子照库存列表手机端的卡片 */
.tile-list { display: flex; flex-direction: column; gap: 8px; width: 100%; margin-top: 10px; }
.tile {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 8px 8px 10px;
  border: 1px solid var(--pcr-border);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.015);
  min-width: 0;
  line-height: 1.5;
}
.tile-cover {
  flex: none;
  width: 72px;
  height: 54px;
  border-radius: 6px;
  overflow: hidden;
  background: #0e1830;
  display: flex;
  align-items: center;
  justify-content: center;
}
.tile-cover img { width: 100%; height: 100%; object-fit: cover; }
.cover-empty { color: #3a4a66; font-size: 20px; }
.tile-body { flex: 1 1 auto; min-width: 0; }
.tile-name { color: #e6edf7; font-size: 14px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tile-sub { display: flex; align-items: center; gap: 8px; margin-top: 2px; font-size: 12px; }
.tile-value { flex: none; display: flex; flex-direction: column; align-items: flex-end; }
.tile-value b { color: #e6edf7; font-size: 14px; font-weight: 600; }
.tile-remove { flex: none; margin-left: 0; }
/* 最下面那张「添加显卡」：虚线卡片，版式与上面的卡一样（左边图位放加号） */
.tile--add { border-style: dashed; cursor: pointer; color: var(--pcr-text-dim); transition: border-color .15s, background .15s; }
.tile--add:hover { border-color: rgba(91, 140, 255, 0.6); background: rgba(91, 140, 255, 0.05); }
.tile--add .tile-name { color: var(--pcr-text-dim); }
.tile-cover--add { background: rgba(255, 255, 255, 0.03); border: 1px dashed var(--pcr-border); font-size: 20px; }
/* 选卡窗口里的候选：整张可点 */
.picker-list { margin-top: 0; max-height: 60vh; overflow-y: auto; min-height: 80px; }
.tile--pick { cursor: pointer; transition: border-color .15s, background .15s; }
.tile--pick:hover { border-color: rgba(91, 140, 255, 0.6); background: rgba(91, 140, 255, 0.05); }
.tile--pick:active { background: rgba(91, 140, 255, 0.1); }

.value-hint { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; margin-top: 4px; font-size: 12px; line-height: 1.6; }
.value-missing { color: #e6a23c; }

/* ── 卡片列表（手机）── */
.p-list { display: flex; flex-direction: column; gap: 8px; }
.p-item {
  padding: 10px 12px; border: 1px solid var(--pcr-border); border-radius: 10px;
  background: rgba(255, 255, 255, 0.015); display: flex; flex-direction: column; gap: 6px; min-width: 0;
}
.p-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; color: #e6edf7; }
.p-paid { margin-left: auto; }
.p-line { display: flex; gap: 8px; font-size: 13px; overflow-wrap: anywhere; }
.p-actions { display: flex; gap: 8px; }
.p-actions .el-button { flex: 1 1 0; margin-left: 0; }

@media (max-width: 768px) {
  .filter { display: flex; width: 100%; }
  .filter :deep(.el-radio-button) { flex: 1 1 0; }
  .filter :deep(.el-radio-button__inner) { width: 100%; }
  :deep(.el-card__body) { padding: 8px; }
  .tile { gap: 8px; }
  .tile-cover { width: 56px; height: 42px; }
}
/* 移除按钮在触屏上放大一点 */
@media (hover: none) {
  .tile-remove.el-button { width: 36px; height: 36px; }
}
</style>

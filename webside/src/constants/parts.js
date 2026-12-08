// 整机部件的模板槽位与「这一行提交不提交」的判断。
//
// 各类型的品牌 / 型号候选原来也写在这里（CPU 只许 Intel / AMD，其余可以现场输入清单外的值）。
// 录入改成一律只能下拉选之后，候选就得是用户自己能增删的数据，搬进了后端的品牌型号字典
// （schema.CATALOG_BRAND_SEEDS 是首次灌入的那份），前端经 meta.brandsOf / modelsOf 按类型取。

import { SELF_USE_STATUSES } from '@/utils/format'

// 一台机器必然有的七个部件槽位，顺序即标签页顺序。它们**每类至少留一件**：
// 不用每次点七下「添加」，也删不到零（详情页在只剩一件时不给删除按钮）。
// 空槽位不会落库，摆着不会污染数据。
// 后端 schema.REQUIRED_PART_TYPES 是同一份清单（库存列表的「录入 x/7」与缺件筛选），两边一起改。
export const DEFAULT_PART_TYPES = ['cpu', 'gpu', 'ram', 'disk', 'motherboard', 'psu', 'cooler']

// 详情页的部件标签页 = 七个必有槽位 + 一个「其他」。机箱这类历史类型没有自己的
// 标签页，统一归到「其他」下面显示——与其为每个小类都挂一个多半是空的标签，不如给个兜底。
export const PART_TABS = [...DEFAULT_PART_TYPES, 'other']

// 这一行归哪个标签页。七个标准类型各归各的，其余一律算「其他」。
export function partTab(partType) {
  return DEFAULT_PART_TYPES.includes(partType) ? partType : 'other'
}

// 「规格」一栏有单独标题的类型（i18n 里的 partSpec.<type>），其余退回 partSpec.other
const SPEC_LABEL_TYPES = ['cpu', 'gpu', 'ram', 'disk', 'motherboard', 'psu', 'cooler', 'case', 'other']

// 一行里「算填过了」的字段。状态、币种这些一建行就有默认值的不算，否则七个默认槽位
// 一摆出来就全成了「有内容」，会被原样存进库，部件数从此显示成 0/6。
// 归属人也算：只给空槽位填了个归属人，说明这一件确实存在，不能因为「没填」被悄悄丢掉
const CONTENT_KEYS = [
  'brand', 'model', 'spec', 'serial_no', 'note', 'owner_id',
  'sale_date', 'sale_amount', 'domestic_shipping_amount'
]

// 这一行填过东西没有。**只看内容**，用于界面上标「未填写」。
// 状态一般不算（理由见上），但「自用」算：自用的不用填售价，给空槽位选个自用就是
// 「这件在、我留着了」的全部内容，不算的话它会被当成空模板丢掉，选的自用悄悄没了
export function hasPartContent(part) {
  if (SELF_USE_STATUSES.has(part.status)) return true
  return CONTENT_KEYS.some((key) => {
    const value = part[key]
    return value !== null && value !== undefined && value !== ''
  })
}

// 这一行要不要提交给后端。注意它和 hasPartContent 不是一回事：
//
//   _keep        —— 这一行是真实存在的：从服务端载入的（库里就有它）、用户自己点
//                   「添加部件」加的、或为了传图刚建出来的。这类行只有用户点「删除
//                   该部件」才会消失，清空文字不会——不然改着改着图片就被级联删了。
//   _media_count —— 传过图，同上。
//   有内容       —— 默认摆出来的七个槽位只是录入模板，填了才落库。
//
// 详情页据此决定提交不提交；判断只此一处，两边不一致就会出现部件莫名多出来或消失。
export function isBlankPart(part) {
  if (part._keep || part._media_count) return false
  return !hasPartContent(part)
}

// 「规格」这一栏的标题按类型换（核心编号 / 容量 / 功率 / 芯片组…），i18n 里对应
// partSpec.<type>；没有单独定义的类型退回 partSpec.other。
export function specLabelKey(partType) {
  return 'partSpec.' + (SPEC_LABEL_TYPES.includes(partType) ? partType : 'other')
}

// 内存一行合几条。上限与后端 PartPayload.quantity 的 le 一致，两边一起改
export const RAM_QUANTITY_MAX = 16

// 部件在列表 / 编辑区标题上的名字。合了几条的内存带上「×N」，不然 2 条 16GB 看着像 1 条
export function partTitle(part) {
  const name = [part.brand, part.model, part.spec].filter(Boolean).join(' ') || '—'
  return part.quantity > 1 ? `${name} ×${part.quantity}` : name
}

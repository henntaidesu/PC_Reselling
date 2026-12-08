# -*- coding: utf-8 -*-
"""整机设备的领域逻辑：一次购入、拆件分售。

**与显卡（cards）的差别只有一处，但它决定了整个模型**：显卡是「一进一出」，
买价和卖价都在同一行上；整机是「一进多出」——花一笔总价买回一台机器，拆成
CPU、显卡、内存、硬盘、主板、电源分别挂出去，于是有**一个购入价、多个出售价**。

所以：

* ``devices``      —— 采购侧。只有一笔总价（purchase_amount）与国际运费。
* ``device_parts`` —— 出售侧。一台设备多行，每行一个出售价格；内存 / 硬盘这类
  一台机器里本来就有好几条的，就是好几行，行数不设上限。

**汇率**沿用与显卡完全一致的口径（见 src.cards 的表格）：购入价与国际运费跟着
设备的 ``purchase_fx_rate``；每个部件的出售价与国内运费跟着**该部件自己**的
``sale_fx_rate``——部件是分别在不同日子卖掉的，共用一个出售汇率会算错。

**利润**：收入 = Σ部件售价；成本 = 购入总价 + 国际运费 + Σ部件国内运费。
部件没卖完时利润仍照此计算，但会带上 ``settled=False``——那是「已回本多少」，
不是最终盈亏。前端据此区分，避免把中途的数字当成结论。

**成本不往部件上分摊**：整机只有一个总价，任何「这条内存成本多少」的拆法都是
硬编出来的假精度（按售价比例分？按市场价分？两种分法能差出一倍），不如不给。
需要看单件贡献时看它的售价与净收入即可。

**资金池**（设了归属人）与显卡完全同一套：这台机器的日元从归属人的池里出，采购侧
成本就不是「金额按购入日牌价折」，而是被吃掉的那几批注资各按各自的换汇价折算再相加。
分摊由 src.funds 按 FIFO 算好后回写在 ``pool_purchase_cny`` / ``pool_intl_cny`` 上，
这里直接取用。出售侧的收入口径不受影响，仍走各部件的 ``sale_fx_rate``；以日元卖掉的
部件，那笔日元按同一个汇率回流到部件的归属人（没填就是整机的）池里，一件一笔
（见 src.funds 的「出售回流」）。
"""

from __future__ import annotations

import datetime as dt
import logging
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from src import catalog, db, people
from src.fx import FxError, get_rate
# 金额换算与序列化的口径必须和显卡完全一致，共用同一份实现而不是再抄一遍：
# 抄一份的下场是某天只改了其中一处，两个页面的合计从此对不上。
from src.cards import (
    _dec, _iso, _purchase_side, _round_jpy, _round_rate, _to_cny, _to_jpy, is_settled, uses_pool
)
from src.schema import CARD_STATUSES, DEVICE_PART_TYPES

log = logging.getLogger(__name__)

_CENT = Decimal("0.01")
_ZERO = Decimal("0")

# 部件在表单 / 详情里的默认排序：先按 DEVICE_PART_TYPES 的顺序，同类再按 sort_order。
_TYPE_ORDER = {name: i for i, name in enumerate(DEVICE_PART_TYPES)}


# ── 管理编号 ────────────────────────────────────────────────────────────── #

def next_mgmt_no(year: Optional[int] = None) -> str:
    """``DEV-2026-0001``。与显卡分开编号，一眼能看出是整机还是单卡。

    同样用 ``MAX(序号)+1`` 而不是 ``COUNT(*)+1``：删掉一台后 COUNT 会退回去，
    下一台就会撞上 mgmt_no 的唯一索引。
    """
    year = year or dt.date.today().year
    prefix = f"DEV-{year}-"
    row = db.query_one(
        "SELECT MAX(CAST(SUBSTRING(mgmt_no, %s) AS UNSIGNED)) AS max_seq "
        "FROM devices WHERE mgmt_no LIKE %s",
        (len(prefix) + 1, prefix + "%"),
    )
    max_seq = int((row or {}).get("max_seq") or 0)
    return f"{prefix}{max_seq + 1:04d}"


# ── 汇率快照 ────────────────────────────────────────────────────────────── #

def resolve_rates(dates: List[Optional[dt.date]]) -> Dict[str, Any]:
    """一次把用到的日期全取完，返回 ``{日期: 牌价结果}`` 与警告列表。

    整机保存一次要取的汇率不止一个（购入日 + 每个部件各自的出售日），逐个现取会把
    同一天重复查好几遍。这里先去重再取；``fx.get_rate`` 本身带库内缓存，去重后基本
    只剩真正的首次查询。取不到不抛异常——录入不该因为汇率接口抽风而中断。
    """
    out: Dict[str, Any] = {"rates": {}, "warnings": []}
    for value in sorted({d for d in dates if d}):
        try:
            result = get_rate(value)
        except FxError as exc:
            out["warnings"].append(f"{value} 汇率获取失败：{exc}")
            continue
        out["rates"][value] = result
        if result["stale"]:
            out["warnings"].append(f"{value} 无牌价，已回退到 {result['rate_date']} 的汇率")
        elif result["rate_date"] != value:
            out["warnings"].append(f"{value} 是非交易日，采用 {result['rate_date']} 的牌价")
    return out


def rate_for(resolved: Dict[str, Any], date_value: Optional[dt.date]) -> Tuple[Any, Any]:
    """从 ``resolve_rates`` 的结果里取某天的 (汇率, 牌价日)，没取到就是 (None, None)。"""
    if not date_value:
        return None, None
    result = resolved["rates"].get(date_value)
    if not result:
        return None, None
    return result["rate"], result["rate_date"]


# ── 金额换算 ────────────────────────────────────────────────────────────── #

def _float(value: Optional[Decimal]) -> Optional[float]:
    if value is None:
        return None
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def part_money(part: Dict[str, Any]) -> Dict[str, Any]:
    """单个部件的出售侧金额。国内运费也走本部件的出售汇率（发货与成交同期）。"""
    rate = part.get("sale_fx_rate")
    sale = _to_cny(part.get("sale_amount"), part.get("sale_currency"), rate)
    domestic = _to_cny(
        part.get("domestic_shipping_amount"), part.get("domestic_shipping_currency"), rate
    )
    net: Optional[Decimal] = None
    if sale is not None:
        net = sale - (domestic or _ZERO)
    return {
        "sale_cny": _float(sale),
        "domestic_shipping_cny": _float(domestic),
        # 国内运费的日元口径：整机的日元总成本要把各部件这一笔加进去，而用哪个汇率
        # 折（本部件的出售汇率）只该在这里判断一次
        "domestic_shipping_jpy": _round_jpy(_to_jpy(
            part.get("domestic_shipping_amount"), part.get("domestic_shipping_currency"), rate
        )),
        # 净收入 = 售价 − 国内运费。不减成本：整机只有一个总价，摊到单件是假精度。
        "net_cny": _float(net),
        "sold": _dec(part.get("sale_amount")) is not None,
        # 填了金额却折不出来（缺汇率）——前端要显示提示，而不是一个空格子
        "incomplete": (
            (_dec(part.get("sale_amount")) is not None and sale is None)
            or (_dec(part.get("domestic_shipping_amount")) is not None and domestic is None)
        ),
    }


def _part_of(raw: Any, converted: Optional[Decimal]) -> Tuple[Decimal, bool]:
    """(计入合计的值, 是否缺口)。压根没填的按 0 计，填了却折不出来才算缺口。"""
    if _dec(raw) is None:
        return _ZERO, False
    if converted is None:
        return _ZERO, True
    return converted, False


def compute_money(device: Dict[str, Any], parts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """整台设备的成本 / 收入 / 利润（全部折成人民币）。

    与显卡同一条原则：某项该折算却折不出来（缺汇率）时，含它的合计返回 None 而不是
    当 0——把缺失当零会算出一个看着正常、实际严重偏高的利润。
    """
    p_rate = device.get("purchase_fx_rate")
    # 走资金池时这两项取 FIFO 分摊的结果，不再用购入日牌价（与显卡同一个函数）
    purchase = _purchase_side(
        device, "purchase_amount", "purchase_currency", "pool_purchase_cny", p_rate)
    intl = _purchase_side(
        device, "intl_shipping_amount", "intl_shipping_currency", "pool_intl_cny", p_rate)
    # 同两项的日元口径（与显卡同一个函数，资金池不影响日元侧——理由见 cards._to_jpy）
    purchase_jpy = _to_jpy(
        device.get("purchase_amount"), device.get("purchase_currency"), p_rate)
    intl_jpy = _to_jpy(
        device.get("intl_shipping_amount"), device.get("intl_shipping_currency"), p_rate)

    cost_total = _ZERO
    cost_incomplete = False
    cost_total_jpy = _ZERO
    cost_jpy_incomplete = False
    for raw, converted, converted_jpy in (
        (device.get("purchase_amount"), purchase, purchase_jpy),
        (device.get("intl_shipping_amount"), intl, intl_jpy),
    ):
        value, missing = _part_of(raw, converted)
        cost_total += value
        cost_incomplete = cost_incomplete or missing
        value_jpy, missing_jpy = _part_of(raw, converted_jpy)
        cost_total_jpy += value_jpy
        cost_jpy_incomplete = cost_jpy_incomplete or missing_jpy

    revenue_total = _ZERO
    revenue_incomplete = False
    domestic_total = _ZERO
    sold_count = 0
    done_count = 0
    for part in parts:
        money = part_money(part)
        if money["sold"]:
            sold_count += 1
        if is_settled(part):
            done_count += 1
        sale_value, sale_missing = _part_of(part.get("sale_amount"), _dec(money["sale_cny"]))
        dom_value, dom_missing = _part_of(
            part.get("domestic_shipping_amount"), _dec(money["domestic_shipping_cny"])
        )
        dom_jpy, dom_jpy_missing = _part_of(
            part.get("domestic_shipping_amount"), _dec(money["domestic_shipping_jpy"])
        )
        revenue_total += sale_value
        domestic_total += dom_value
        cost_total_jpy += dom_jpy
        revenue_incomplete = revenue_incomplete or sale_missing
        cost_incomplete = cost_incomplete or dom_missing
        cost_jpy_incomplete = cost_jpy_incomplete or dom_jpy_missing
    cost_total += domestic_total

    part_count = len(parts)
    has_revenue = sold_count > 0

    profit: Optional[Decimal] = None
    margin: Optional[float] = None
    recovery: Optional[float] = None
    if not cost_incomplete and not revenue_incomplete:
        profit = revenue_total - cost_total
        if revenue_total > 0:
            margin = float((profit / revenue_total * 100).quantize(_CENT, rounding=ROUND_HALF_UP))
        if cost_total > 0:
            recovery = float(
                (revenue_total / cost_total * 100).quantize(_CENT, rounding=ROUND_HALF_UP)
            )

    return {
        "purchase_cny": _float(purchase),
        "intl_shipping_cny": _float(intl),
        "domestic_shipping_cny": _float(domestic_total),
        "sale_cny": _float(revenue_total) if has_revenue else None,
        "cost_total_cny": None if cost_incomplete else _float(cost_total),
        "cost_total_jpy": None if cost_jpy_incomplete else _round_jpy(cost_total_jpy),
        "profit_cny": _float(profit),
        "profit_margin": margin,
        # 回本率 = 已收回 ÷ 总成本。部件没卖完时它比「利润」更有意义
        "recovery": recovery,
        "part_count": part_count,
        "sold_count": sold_count,
        # 部件全部处理完（卖掉，或留着自用——见 cards.is_settled），利润才是最终数字；
        # 否则它只是「目前收回了多少」。自用的那几件没有收入，已售件数里不算它们
        "settled": part_count > 0 and done_count == part_count,
        "incomplete": cost_incomplete or revenue_incomplete,
        # 采购成本是按资金池的注资汇率算的（前端据此标注，别让人以为用的是当日牌价）
        "from_pool": uses_pool(device),
        "pool_fx_rate": _round_rate(device.get("pool_fx_rate")),
    }


def part_expected_sale(part: Dict[str, Any], prices: catalog.PriceMap) -> Optional[Decimal]:
    """这一行没处理的部件按预计售价能卖多少（单价 × 数量；内存的单价按型号 × 容量查）。处理完的、不估价的类型、
    查不到价的都给 None。"""
    if is_settled(part) or not catalog.is_priced(part.get("part_type")):
        return None
    price = catalog.lookup(prices, part.get("part_type"), part.get("model"), part.get("spec"))
    return None if price is None else price * int(part.get("quantity") or 1)


def expected_money(parts: List[Dict[str, Any]], money: Dict[str, Any],
                   prices: catalog.PriceMap) -> Dict[str, Any]:
    """整台按预计售价卖完能赚多少（口径见 src.catalog）。

    已卖的部件用实际售价，没处理的显卡 / 内存部件按预计售价 × 数量（别的类型不估，见
    catalog.PRICED_CATEGORIES），自用的没有收入。没处理却查不到预计售价的按 0 收入计入——与库存页总利润同一个口径（inventory_api.stats），只会偏
    保守、不会虚高；缺几件由 ``expected_missing`` 报给页面标出来，别让人把它当成完整的估算。
    """
    out: Dict[str, Any] = {
        "expected_sale_cny": None, "expected_profit_cny": None,
        # 没处理的部件里查得到价的那几件按预计售价能收回多少（库存页总利润要单独加它）
        "expected_pending_cny": None, "expected_missing": 0,
    }
    if money["settled"] or not parts:
        return out
    revenue = _dec(money["sale_cny"]) or _ZERO
    pending = _ZERO
    missing = 0
    for part in parts:
        if is_settled(part) or not catalog.is_priced(part.get("part_type")):
            continue
        value = part_expected_sale(part, prices)
        if value is None:
            missing += 1
        else:
            pending += value
    revenue += pending
    out["expected_pending_cny"] = _float(pending)
    out["expected_missing"] = missing
    # incomplete = 某处缺汇率：已卖部件的收入或成本不准，估出来的也不准
    if money["incomplete"]:
        return out
    out["expected_sale_cny"] = _float(revenue)
    if money["cost_total_cny"] is not None:
        out["expected_profit_cny"] = _float(revenue - Decimal(str(money["cost_total_cny"])))
    return out


# ── 序列化 ──────────────────────────────────────────────────────────────── #

def serialize_part(row: Dict[str, Any], names: Optional[Dict[int, str]] = None,
                   prices: Optional[catalog.PriceMap] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = dict(row)
    # 部件自己的归属人（None = 跟随整机，不在这里回退），名字现查，理由见 cards.serialize
    out["owner"] = people.name_of(row.get("owner_id"), names)
    for key in ("sale_date", "sale_fx_date", "created_at", "updated_at"):
        out[key] = _iso(row.get(key))
    for key in ("sale_amount", "domestic_shipping_amount", "sale_fx_rate"):
        value = row.get(key)
        out[key] = float(value) if value is not None else None
    out["quantity"] = int(row.get("quantity") or 1)
    out["money"] = part_money(row)
    out["money"]["expected_sale_cny"] = _float(part_expected_sale(
        row, catalog.price_map() if prices is None else prices))
    return out


def serialize(row: Dict[str, Any], parts: Optional[List[Dict[str, Any]]] = None,
              names: Optional[Dict[int, str]] = None,
              prices: Optional[catalog.PriceMap] = None) -> Dict[str, Any]:
    """数据库行 → API 响应。Decimal / date 都不是 JSON 原生类型，必须显式转。
    ``owner`` 换成归属人现在的显示名，``names`` / ``prices`` 的用法同 cards.serialize。"""
    parts = parts or []
    names = people.names() if names is None else names
    prices = catalog.price_map() if prices is None else prices
    out: Dict[str, Any] = dict(row)
    for key in ("purchase_date", "purchase_fx_date", "created_at", "updated_at"):
        out[key] = _iso(row.get(key))
    for key in ("purchase_amount", "intl_shipping_amount", "purchase_fx_rate",
                "pool_purchase_cny", "pool_intl_cny", "pool_fx_rate"):
        value = row.get(key)
        out[key] = float(value) if value is not None else None
    # 两列已停用（资金池改由归属人决定，见 cards.uses_pool），不再下发
    out.pop("fund_source", None)
    out.pop("pool_confirmed_at", None)
    out["owner"] = people.name_of(row.get("owner_id"), names)
    out["money"] = compute_money(row, parts)
    out["money"].update(expected_money(parts, out["money"], prices))
    out["parts"] = [serialize_part(p, names, prices) for p in parts]
    return out


def load_parts(device_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    """批量取多台设备的部件，按 device_id 分组。

    列表页每行都要算成本与利润，而那要用到该行的全部部件。逐台查一次是典型的
    N+1——20 台就是 20 次往返，这里一次 IN 查询全取回来再分组。
    """
    if not device_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(device_ids))
    rows = db.query(
        "SELECT * FROM device_parts WHERE device_id IN ({ph}) "
        "ORDER BY device_id, sort_order, id".format(ph=placeholders),
        device_ids,
    )
    grouped: Dict[int, List[Dict[str, Any]]] = {did: [] for did in device_ids}
    for row in rows:
        grouped.setdefault(row["device_id"], []).append(row)
    return grouped


def _load_flat_media(table: str, fk: str, owner_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    """一次 IN 查询取回一批归属方的平铺图片，按归属 id 分组。整机与部件两张媒体表
    同构，只差表名和外键列（与 media_api._FLAT_OWNERS 同一个道理），所以共用这一份。
    表名与列名只来自下面两个调用方写死的常量，不经用户输入。"""
    if not owner_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(owner_ids))
    rows = db.query(
        f"SELECT id, {fk}, kind, stored_name, public_url, filename, "
        f"mime_type, size_bytes, sort_order, created_at "
        f"FROM {table} WHERE {fk} IN ({placeholders}) "
        f"ORDER BY {fk}, sort_order, id",
        owner_ids,
    )
    grouped: Dict[int, List[Dict[str, Any]]] = {oid: [] for oid in owner_ids}
    for row in rows:
        item = dict(row)
        item["created_at"] = _iso(row.get("created_at"))
        item["size_bytes"] = int(row["size_bytes"]) if row.get("size_bytes") is not None else None
        grouped.setdefault(row[fk], []).append(item)
    return grouped


def load_media(device_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    """批量取多台设备自己的图，按 device_id 分组（口径与 cards.load_media 一致）。

    库存列表每行要显示一张封面，逐行查一次就是 N+1。
    """
    return _load_flat_media("device_media", "device_id", device_ids)


def load_part_media(part_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    """批量取多个部件的图，按 part_id 分组。库存列表把部件单独列成一行时拿它当封面。"""
    return _load_flat_media("device_part_media", "part_id", part_ids)


def part_media_counts(part_ids: List[int]) -> Dict[int, int]:
    """一次数完这批部件各有几张图。逐个部件查一次就是 N+1，一台机器十来个部件就是
    十来次往返。"""
    if not part_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(part_ids))
    rows = db.query(
        "SELECT part_id, COUNT(*) AS n FROM device_part_media "
        "WHERE part_id IN ({ph}) GROUP BY part_id".format(ph=placeholders),
        part_ids,
    )
    return {int(r["part_id"]): int(r["n"]) for r in rows}


def type_rank(part_type: Optional[str]) -> int:
    """部件类型的展示顺序，未知类型排最后。"""
    return _TYPE_ORDER.get(part_type or "", len(_TYPE_ORDER))


def log_status(device_id: int, from_status: Optional[str], to_status: str, note: str = "") -> None:
    """写一条状态流转记录。与 ``cards.log_status`` 同构，只是换了一张表。

    状态没变就不写：表单是实时自动保存的，改个备注也会 PUT 一次，不挡掉的话时间线
    几秒钟就被同一个状态刷满，真正的流转反而淹没在里面。
    """
    if from_status == to_status:
        return
    db.execute(
        "INSERT INTO device_status_logs (device_id, from_status, to_status, note) "
        "VALUES (%s, %s, %s, %s)",
        (device_id, from_status, to_status, (note or "")[:500]),
    )


def validate_status(status: Optional[str]) -> str:
    status = (status or "purchased").strip()
    if status not in CARD_STATUSES:
        raise ValueError(f"未知状态：{status}")
    return status

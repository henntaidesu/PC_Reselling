# -*- coding: utf-8 -*-
"""汇率服务：缓存 → 数据源 → 降级，三层依次尝试。

数据源按日期分工（理由见 providers.py 的模块说明）：**今天及以后**用中国银行实时牌价
（哪一列由用户选），**历史日期**用欧洲央行参考价。

取一天的汇率分两步：

1. 按「中行 → ECB」逐个源，先查这个源的**本地缓存**（fx_rates 表），没有就**问数据源**，
   再不行换下一个源。某天录过货就有当天的中行价，之后回头再查那天也用它；历史日期
   不问中行（它只有实时价），由 ECB 补上。拿到后连同「实际牌价日」一起写进缓存，
   历史牌价一经公布就永远不变，缓存下来永久有效。
2. 都不可用（断网、接口挂了）时**降级**：用缓存里不晚于目标日期的最近一条。
   宁可用一条略旧但明确标注了日期的汇率，也不要让「录一张卡」这件事被网络卡死。

都拿不到才抛 FxError，由调用方决定是拒绝保存还是留空等以后补。
"""

from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal
from typing import Dict, Optional

from src import db, settings_store
from src.fx.providers import (
    DEFAULT_LIVE,
    HISTORY_PROVIDER,
    LIVE_PROVIDERS,
    ProviderError,
    get_provider,
)

log = logging.getLogger(__name__)

# 汇率口径：rate = 「100 日元 = 多少人民币」（约 4.32），与银行牌价的写法一致。
# 日元折人民币是 **× rate ÷ RATE_UNIT**。这几个常量是全系统唯一定义汇率口径的地方，
# 换口径要四件事一起做：改这里、改 cards._to_cny / funds._to_cny 的算式、改前端
# format.js 的 RATE_UNIT 与小数位、给库里的存量汇率写一条换算迁移（fx_quotes 的五列也是这个口径，一起换）
# （schema._migrate_fx_rate_direction 里按「旧标记 → 换算表达式」登记一条即可）。
BASE = "JPY"
QUOTE = "CNY"

# 汇率的计价单位：多少人民币兑 RATE_UNIT 日元。数据源给的是 1 日元 = ? 人民币
# （0.0432 这种量级），乘进来一次之后，库里、接口上、页面上流转的就都是同一个口径了。
RATE_UNIT = 100

SETTING_SOURCE = "fx_source"
SETTING_AUTO = "fx_auto_fetch"


class FxError(RuntimeError):
    """汇率取不到。"""


def live_source() -> str:
    """当天用的中行牌价列。老库里存的是 ``ecb``（原来只有这一个源），不认识的一律回到默认列。"""
    key = (settings_store.get(SETTING_SOURCE) or "").strip().lower()
    return key if key in LIVE_PROVIDERS else DEFAULT_LIVE


def sources() -> tuple:
    """缓存的查找顺序：同一天两个源都有时，中行价优先。"""
    return (live_source(), HISTORY_PROVIDER)


def auto_fetch_enabled() -> bool:
    return settings_store.get_bool(SETTING_AUTO, default=True)


def _cache_get(date: dt.date, base: str, quote: str, source: str) -> Optional[Dict]:
    return db.query_one(
        "SELECT rate_date, rate, source FROM fx_rates "
        "WHERE rate_date = %s AND base = %s AND quote = %s AND source = %s",
        (date, base, quote, source),
    )


def _cache_get_nearest(date: dt.date, base: str, quote: str, live: str) -> Optional[Dict]:
    """降级用：两个源里不晚于 date 的最近一条，同一天的话取中行。"""
    return db.query_one(
        "SELECT rate_date, rate, source FROM fx_rates "
        "WHERE rate_date <= %s AND base = %s AND quote = %s AND source IN (%s, %s) "
        "ORDER BY rate_date DESC, source = %s DESC LIMIT 1",
        (date, base, quote, live, HISTORY_PROVIDER, live),
    )


def _cache_put(date: dt.date, base: str, quote: str, source: str, rate: float) -> None:
    db.execute(
        "INSERT INTO fx_rates (rate_date, base, quote, rate, source) VALUES (%s, %s, %s, %s, %s) "
        "ON DUPLICATE KEY UPDATE rate = VALUES(rate), fetched_at = CURRENT_TIMESTAMP",
        (date, base, quote, round(float(rate), 8), source),
    )


def _scaled(rate: float) -> float:
    """数据源的「1 日元 = ? 人民币」换成本系统的「RATE_UNIT 日元 = ? 人民币」。

    只在这一个地方换：缓存表里存的也是换算后的值，所以读缓存的路径不用再乘一遍。
    """
    return round(float(rate) * RATE_UNIT, 8)


def get_rate(
    date: dt.date | str,
    base: str = BASE,
    quote: str = QUOTE,
    allow_network: bool = True,
) -> Dict:
    """取某天的 base→quote 汇率（口径是「RATE_UNIT 日元 = ? 人民币」）。

    返回 ``{"rate": float, "rate_date": date, "source": str, "stale": bool}``。
    ``stale=True`` 表示走了降级路径，用的是比请求日期更早的一条牌价——界面上要提示，
    否则用户看到一个数字却不知道它其实不是那天的。
    """
    if isinstance(date, str):
        try:
            date = dt.date.fromisoformat(date.strip()[:10])
        except ValueError as exc:
            raise FxError(f"日期格式不正确：{date!r}") from exc
    live = live_source()
    is_live = date >= dt.date.today()

    # 按源逐个「先缓存后网络」，而不是先把两个源的缓存都查一遍：今天的 ECB 缓存
    # （老版本给今天建的别名，或者中行不通时 ECB 顶上的那条）会挡在中行前面，
    # 今天就永远取不到中行价了。
    for source in (live, HISTORY_PROVIDER):
        cached = _cache_get(date, base, quote, source)
        if cached:
            return {
                "rate": float(cached["rate"]),
                "rate_date": cached["rate_date"],
                "source": source,
                "stale": False,
            }
        # 中行只有实时价，历史日期问它只会被拒，只查它的缓存（那天录过货才有）
        if not allow_network or (source == live and not is_live):
            continue
        try:
            rate, actual = get_provider(source).fetch(date, base, quote)
        except ProviderError as exc:
            log.warning("汇率源 %s 取 %s 失败：%s", source, date, exc)
            continue
        rate = _scaled(rate)
        # 请求日 8/30（周日）实际拿到 8/28 的牌价时，两个日期都要落库：
        # 8/28 是真实牌价，8/30 建成别名，下次查 8/30 直接命中，不再打网络。
        # 例外是中行不通、拿 ECB 顶今天的时候不建别名：ECB 当天的价要到欧洲下午才发布，
        # 此前拿到的是上一个工作日的，别名一落库，这一天往后就永远是那个旧价。
        _cache_put(actual, base, quote, source, rate)
        if actual != date and (source == live or not is_live):
            _cache_put(date, base, quote, source, rate)
        return {"rate": float(rate), "rate_date": actual, "source": source, "stale": False}

    fallback = _cache_get_nearest(date, base, quote, live)
    if fallback:
        return {
            "rate": float(fallback["rate"]),
            "rate_date": fallback["rate_date"],
            "source": fallback["source"],
            "stale": True,
        }

    raise FxError(
        f"取不到 {date.isoformat()} 的 {base}→{quote} 汇率："
        f"本地无缓存，且汇率接口当前不可用。可以在卡片上手工填写汇率。"
    )


def latest(base: str = BASE, quote: str = QUOTE) -> Dict:
    return get_rate(dt.date.today(), base, quote)


def refresh_range(start: dt.date, end: dt.date, base: str = BASE, quote: str = QUOTE) -> int:
    """批量补齐一段日期的缓存，返回新写入的条数。用于「预热最近三个月」。

    只能补 ECB：中行没有历史接口。今天的中行价不在这里取，下一次 get_rate 自然会取到。
    """
    if start > end:
        start, end = end, start
    source = HISTORY_PROVIDER
    try:
        rates = get_provider(source).fetch_range(start, end, base, quote)
    except ProviderError as exc:
        raise FxError(str(exc)) from exc
    for day, rate in rates.items():
        _cache_put(day, base, quote, source, _scaled(rate))
    return len(rates)


QUOTE_SOURCE = "boc"

# 中行的源 key → fx_quotes 的列名
QUOTE_COLUMNS = {
    "boc_spot_buy": "spot_buy",
    "boc_cash_buy": "cash_buy",
    "boc_spot_sell": "spot_sell",
    "boc_cash_sell": "cash_sell",
    "boc_mid": "mid",
}


def record_boc_snapshot(base: str = BASE, quote: str = QUOTE) -> Dict:
    """抓一次中行牌价：整行存进 fx_quotes（永久），并补上发布当天的日汇率缓存。

    返回 ``{"published_at": datetime, "inserted": bool}``。``inserted=False`` 是中行自上次
    抓取以来没发布新价，不算失败。

    日汇率缓存用 INSERT IGNORE：一天的价以当天第一次取到的为准（理由见 providers.py），
    后面每小时再抓到的只进 fx_quotes，不改已经落库的日价——否则上午录的货和下午回头查
    同一天，得到的是两个数。定时任务因此让「没录货的日子」也有中行价，过后补录那几天的货
    就不用退到 ECB。
    """
    try:
        snap = LIVE_PROVIDERS[DEFAULT_LIVE]().snapshot(base, quote)
    except ProviderError as exc:
        raise FxError(str(exc)) from exc
    published_at = snap["published_at"]
    scaled = {key: (_scaled(v) if v else None) for key, v in snap["rates"].items()}
    columns = [QUOTE_COLUMNS[key] for key in QUOTE_COLUMNS]
    inserted = db.execute(
        f"INSERT IGNORE INTO fx_quotes (source, base, quote, published_at, {', '.join(columns)}, fetched_at) "
        f"VALUES (%s, %s, %s, %s, {', '.join(['%s'] * len(columns))}, %s)",
        (QUOTE_SOURCE, base, quote, published_at, *[scaled.get(k) for k in QUOTE_COLUMNS], dt.datetime.now()),
    )
    for key, rate in scaled.items():
        if rate is not None:
            db.execute(
                "INSERT IGNORE INTO fx_rates (rate_date, base, quote, rate, source) "
                "VALUES (%s, %s, %s, %s, %s)",
                (published_at.date(), base, quote, rate, key),
            )
    return {"published_at": published_at, "inserted": bool(inserted)}


def convert(
    amount: Optional[Decimal | float],
    from_currency: str,
    to_currency: str,
    rate: Optional[Decimal | float],
) -> Optional[Decimal]:
    """按给定汇率换算金额。

    只认 JPY 和 CNY 两种币，且 ``rate`` 恒定是「RATE_UNIT 日元 = ? 人民币」（约 4.32）。传进来的
    rate 一律是卡片行上存好的快照，这个函数**不去取汇率**——利润展示必须完全由行内数据
    决定，否则同一条记录在不同时刻会算出不同的利润。
    """
    if amount is None:
        return None
    amount = Decimal(str(amount))
    from_currency = (from_currency or "").upper()
    to_currency = (to_currency or "").upper()
    if from_currency == to_currency:
        return amount
    if rate is None:
        return None
    rate = Decimal(str(rate))
    if rate <= 0:
        return None
    # rate = RATE_UNIT 日元 = rate 人民币，所以两个方向都要带上这个单位。
    if from_currency == "JPY" and to_currency == "CNY":
        return amount * rate / RATE_UNIT
    if from_currency == "CNY" and to_currency == "JPY":
        return amount * RATE_UNIT / rate
    return None

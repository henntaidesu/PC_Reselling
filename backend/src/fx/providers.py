# -*- coding: utf-8 -*-
"""汇率数据源：中国银行实时牌价 + 欧洲央行历史参考价。

两个源分工，不是二选一（谁管哪些日期由 service.py 决定）：

- **中国银行**（boc.cn/sourcedb/whpj）管**今天**。实际换汇是在中行做的，用它的牌价算成本才
  贴近真实花出去的钱。但中行**只公开实时牌价**：历史查询接口挂着极验验证码，不能也不该
  绕过。所以它只能给「现在」的价，录入当天取一次落进缓存，这一天往后就一直有中行价。
  牌价一天里会变几十次，缓存以当天第一次取到的为准——同一天录的几件货用同一个价，
  比「谁录得晚谁的价不一样」更好对账。
- **欧洲央行**（经 Frankfurter）管**历史日期**：补录几个月前买的货、补齐走势图。

中行牌价分五列，选哪一列由用户在汇率页上定，每一列注册成一个独立的源 key——缓存表
按 source 分开存，混在一个 key 下，换列之后读到的就是另一列的旧值。

关于 ECB 的两点事实，直接决定了上层怎么用它：

1. **ECB 不直接发布 JPY/CNY**。它发布的是以 EUR 为基准的一篮子汇率，JPY→CNY 是由
   EUR/JPY 和 EUR/CNY 交叉算出来的（Frankfurter 帮我们算好了）。所以这是个参考中间价，
   与中行的买卖价有差距（现汇卖出价通常高出约 0.5%～1%），历史与当天的数会有这一截接缝。

2. **只有欧洲的工作日有数据**。周末、元旦、复活节这些日子 ECB 不发牌价。Frankfurter
   对历史日期的处理是「回退到不晚于该日的最近一个发布日」，并在响应的 date 字段里
   告诉你实际用的是哪天。我们把这个实际日期一并存下来，界面上要能看出「你 8/30 买的卡，
   用的是 8/28 的牌价」。

所有源的 ``fetch`` 都返回「1 日元 = ? 人民币」，换成系统口径只在 service._scaled() 里做一次。
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Dict, Optional, Tuple

import requests

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 12


class ProviderError(RuntimeError):
    """数据源不可用（网络不通、返回格式不对、没有该币种）。"""


class FrankfurterProvider:
    """https://frankfurter.dev —— 欧洲央行数据，免费、无需 API Key、无调用配额。"""

    key = "ecb"
    label = "欧洲央行（Frankfurter）"

    # 主域名挂了还有备用域名。两个域名后面是同一份数据，只是入口不同。
    BASES = ("https://api.frankfurter.dev/v1", "https://api.frankfurter.app")

    def __init__(self, timeout: int = DEFAULT_TIMEOUT):
        self.timeout = timeout

    def _get(self, path: str, params: Dict[str, str]) -> dict:
        last_error: Optional[Exception] = None
        for base in self.BASES:
            url = f"{base}{path}"
            try:
                response = requests.get(url, params=params, timeout=self.timeout)
                response.raise_for_status()
                return response.json()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                log.debug("汇率源 %s 请求失败，尝试下一个入口：%s", url, exc)
        raise ProviderError(f"汇率接口不可用：{last_error}")

    def fetch(self, date: dt.date, base: str, quote: str) -> Tuple[float, dt.date]:
        """取指定日期的 base→quote 汇率。

        返回 ``(汇率, 实际牌价日)``。实际牌价日可能早于请求日期（周末/节假日回退）。
        请求未来日期时 ECB 只能给出最新一天，这里同样如实返回它的日期。
        """
        payload = self._get(f"/{date.isoformat()}", {"base": base, "symbols": quote})
        rates = payload.get("rates") or {}
        if quote not in rates:
            raise ProviderError(f"汇率源未返回 {base}→{quote} 的数据（{date.isoformat()}）")
        try:
            rate = float(rates[quote])
        except (TypeError, ValueError) as exc:
            raise ProviderError(f"汇率值不是数字：{rates[quote]!r}") from exc
        if rate <= 0:
            raise ProviderError(f"汇率值非法：{rate}")

        actual = date
        raw_date = payload.get("date")
        if isinstance(raw_date, str):
            try:
                actual = dt.date.fromisoformat(raw_date)
            except ValueError:
                # 接口换了日期格式也不该让整个请求失败，退回用请求日期
                log.warning("汇率接口返回了无法解析的日期：%r", raw_date)
        return rate, actual

    def fetch_range(
        self, start: dt.date, end: dt.date, base: str, quote: str
    ) -> Dict[dt.date, float]:
        """区间批量拉取，用于「补全最近 N 天」。一次请求顶 N 次，别用循环去打单日接口。"""
        payload = self._get(
            f"/{start.isoformat()}..{end.isoformat()}", {"base": base, "symbols": quote}
        )
        out: Dict[dt.date, float] = {}
        for day, values in (payload.get("rates") or {}).items():
            try:
                out[dt.date.fromisoformat(day)] = float(values[quote])
            except (ValueError, KeyError, TypeError):
                continue
        return out


class BocProvider:
    """https://www.boc.cn/sourcedb/whpj/ —— 中国银行外汇牌价，只有实时价。

    页面是服务端直出的 HTML 表格，每种货币一行 ``<tr data-currency='日元'>``，依次是
    货币名称、现汇买入、现钞买入、现汇卖出、现钞卖出、中行折算价、发布日期时间、发布时间。
    牌价单位是「100 外币 = ? 人民币」，这里除掉 100 交回「1 日元 = ? 人民币」，与 ECB 同一份契约。
    """

    URL = "https://www.boc.cn/sourcedb/whpj/"
    UNIT = 100
    CURRENCY_NAMES = {"JPY": "日元", "USD": "美元", "EUR": "欧元", "HKD": "港币"}

    # 子类只改这三个
    key = "boc"
    label = "中国银行"
    column = 3  # 表格里的第几列（0 是货币名称）

    def __init__(self, timeout: int = DEFAULT_TIMEOUT):
        self.timeout = timeout

    def _row(self, base: str) -> list:
        name = self.CURRENCY_NAMES.get(base.upper())
        if not name:
            raise ProviderError(f"中行牌价不支持 {base}")
        try:
            response = requests.get(
                self.URL, timeout=self.timeout, headers={"User-Agent": "Mozilla/5.0"}
            )
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"中行牌价页面不可用：{exc}") from exc
        # 页面声明了 utf-8，但响应头不带 charset，requests 会按 ISO-8859-1 解，中文全成乱码
        response.encoding = "utf-8"
        match = re.search(
            rf"<tr[^>]*data-currency=['\"]{name}['\"][^>]*>(.*?)</tr>", response.text, re.S
        )
        if not match:
            raise ProviderError(f"中行牌价页面里找不到「{name}」这一行，页面结构可能改了")
        return [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", match.group(1), re.S)]

    def snapshot(self, base: str, quote: str) -> Dict:
        """整行取下来：``{"published_at": datetime, "rates": {源 key: 1 日元 = ? 人民币 或 None}}``。

        定时抓取要五列一起存，单列取价也走这里，页面只解析一处。某列是空的（有的币种
        没有现钞价）记 None，不当成取价失败——那是这一列的事，不该连累别的列。
        """
        if quote.upper() != "CNY":
            raise ProviderError(f"中行牌价只有对人民币的价，不支持 {base}→{quote}")
        cells = self._row(base)
        if len(cells) < 7:
            raise ProviderError(f"中行牌价行的列数不对：{cells!r}")
        try:
            # 「2026/12/11 01:45:42」，北京时间
            published_at = dt.datetime.strptime(cells[6][:19], "%Y/%m/%d %H:%M:%S")
        except ValueError as exc:
            raise ProviderError(f"中行牌价的发布时间无法解析：{cells[6]!r}") from exc
        rates: Dict[str, Optional[float]] = {}
        for key, cls in LIVE_PROVIDERS.items():
            try:
                value = float(cells[cls.column]) / self.UNIT
            except ValueError:
                value = None
            rates[key] = value if value and value > 0 else None
        return {"published_at": published_at, "rates": rates}

    def fetch(self, date: dt.date, base: str, quote: str) -> Tuple[float, dt.date]:
        """取当前牌价，返回 ``(汇率, 发布日)``。

        请求日期早于发布日就拒绝：中行给不了那天的价，拿今天的价顶上会被 service 当成
        那天的真实牌价永久缓存。
        """
        snap = self.snapshot(base, quote)
        published = snap["published_at"].date()
        if date < published:
            raise ProviderError(f"中行只公开实时牌价，查不到 {date.isoformat()} 的价")
        rate = snap["rates"].get(self.key)
        if rate is None:
            raise ProviderError(f"{self.label}当前没有数值")
        return rate, published

    def fetch_range(
        self, start: dt.date, end: dt.date, base: str, quote: str
    ) -> Dict[dt.date, float]:
        raise ProviderError("中行只公开实时牌价，不能按区间补历史")


class BocSpotSell(BocProvider):
    key = "boc_spot_sell"
    label = "中国银行 · 现汇卖出价"
    column = 3


class BocCashSell(BocProvider):
    key = "boc_cash_sell"
    label = "中国银行 · 现钞卖出价"
    column = 4


class BocSpotBuy(BocProvider):
    key = "boc_spot_buy"
    label = "中国银行 · 现汇买入价"
    column = 1


class BocCashBuy(BocProvider):
    key = "boc_cash_buy"
    label = "中国银行 · 现钞买入价"
    column = 2


class BocMid(BocProvider):
    key = "boc_mid"
    label = "中国银行 · 中行折算价"
    column = 5


# 当天用的实时源，汇率页上让用户挑的就是这几个
LIVE_PROVIDERS = {p.key: p for p in (BocSpotSell, BocCashSell, BocSpotBuy, BocCashBuy, BocMid)}
# 默认现汇卖出价：在中行用人民币买日元付货款，银行按这一列收钱，成本就是它
DEFAULT_LIVE = BocSpotSell.key
# 历史日期固定走 ECB，不给选——中行的历史接口要过验证码，没有第二个可选项
HISTORY_PROVIDER = FrankfurterProvider.key

PROVIDERS = {FrankfurterProvider.key: FrankfurterProvider, **LIVE_PROVIDERS}


def get_provider(key: str):
    cls = PROVIDERS.get((key or "").strip().lower())
    if cls is None:
        raise ProviderError(f"未知汇率源：{key}")
    return cls()

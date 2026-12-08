# -*- coding: utf-8 -*-
"""品牌 / 型号字典与预计售价。

**字典按部件类型分**（``schema.CATALOG_CATEGORIES``）：单卡算显卡（gpu），整机部件按自己的
``part_type``。同一个名字在不同类型下是两条（ASUS 的显卡、ASUS 的主板）。型号独立于品牌——
型号是芯片 / 规格名（RTX 4090、i9-13900K、DDR5 16GB），哪家做的都是同一个型号。

**录入只能从字典里选**，不能现场输入：一个可以随手敲的品牌框，几台机器之后同一个厂商就会有
三种写法，按品牌、按型号归类和估价全都对不上。字典在「品牌型号」页维护。卡片 / 部件上存的
仍是名字字符串，不是字典 id——删掉字典里的一条不会动已经录进去的货（与购买平台同一个道理），
也因此**字典里的名字不给改**：改名等于让所有用过它的货和字典断开。

**预计售价**挂在型号上，人民币、单件。没卖的货按它估「如果按预计价卖掉能赚多少」。
**只有 ``schema.PRICED_CATEGORIES`` 里的类型（目前只有显卡）参与**：别的类型即使字典里
填了价也不读，整机里没卖的 CPU / 内存这些既不计入预计收入、也不算「缺价」：

- 单卡：预计利润 = 型号预计售价 − 总成本。
- 整机：预计收入 = 已卖部件的实际售价 + 没处理的显卡部件按型号预计售价 × 数量；预计利润 =
  预计收入 − 总成本。自用的部件没有收入，按 0 计。
- 成本缺汇率时预计利润给 None（与真实利润同一条「缺汇率不当零」）。
- **没卖却查不到预计售价的显卡按 0 收入计入**，并报出缺几件（``expected_missing``）：整机里
  填了价的部件照样算进来，库存页的总利润也是这个口径。这样只会把利润估低、不会估高，
  与「缺汇率不当零」防的是同一件事——别算出一个偏高的数。页面上缺价时一定要标出件数，
  别让人把它当成完整的估算。
- 已经处理完的货（卖了 / 自用，见 ``cards.is_settled``）不再给预计值：真实利润已经有了。

这里只管字典本身与按名字查价；预计利润的算式在 ``cards.expected_money`` /
``devices.expected_money``，跟真实利润放在一起，口径改起来是一处。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, Optional, Tuple

from src import db
from src.schema import PRICED_CATEGORIES

PriceMap = Dict[Tuple[str, str], Decimal]


def price_map() -> PriceMap:
    """全部填了预计售价的型号：``(类型, 小写名字) → 单价``。

    列表一次要估几百行，逐行查字典是 N+1；字典本身只有几十上百条，一次取回来查表即可。
    名字按小写比，与库里不分大小写的唯一键一致——字典里是 RTX 4090、货上录的是 rtx 4090，
    在 MySQL 看来是同一条，这里也得当同一条。
    """
    rows = db.query(
        "SELECT category, name, expected_price FROM gpu_models WHERE expected_price IS NOT NULL "
        f"AND category IN ({', '.join(['%s'] * len(PRICED_CATEGORIES))})",
        PRICED_CATEGORIES,
    )
    return {(r["category"], r["name"].strip().lower()): Decimal(str(r["expected_price"]))
            for r in rows}


def is_priced(category: Optional[str]) -> bool:
    """这一类估不估预计售价。不估的类型既不计入预计收入、也不算缺价。"""
    return category in PRICED_CATEGORIES


def lookup(prices: PriceMap, category: Optional[str], model: Optional[str]) -> Optional[Decimal]:
    """按类型 + 型号名查单件预计售价；没录型号、字典里没有、或没填价都是 None。"""
    if not category or not model or not str(model).strip():
        return None
    return prices.get((category, str(model).strip().lower()))

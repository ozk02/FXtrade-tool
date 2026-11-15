"""戦略の共通インターフェース。

戦略は「現在の足」と「現在ポジションの有無」を受け取り、シグナルを返すだけの
純粋なロジックに保つ。発注・約定・残高管理はエンジン/ブローカー側の責務とする。
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from ..models import Candle, Position, Side


class SignalType(enum.Enum):
    HOLD = "HOLD"
    ENTER = "ENTER"   # 新規建て（ノーポジ時）
    ADD = "ADD"       # 増し玉（ナンピン: 同方向に積み増す）
    EXIT = "EXIT"     # 手仕舞い（全決済）


@dataclass
class Signal:
    type: SignalType
    side: Optional[Side] = None  # ENTER / ADD のときの方向
    reason: str = ""
    # ENTER/ADD のロットを基準サイズの何倍にするか（ナンピンのマーチンゲール等に使う）。
    size_mult: Decimal = Decimal("1")
    # EXIT の約定価格。None なら足の終値で決済する。
    # 足の途中で損切り/利確の水準に届いた場合に、その水準の価格を入れる。
    price: Optional[Decimal] = None

    @classmethod
    def hold(cls) -> "Signal":
        return cls(SignalType.HOLD)

    @classmethod
    def enter(cls, side: Side, reason: str = "", size_mult=Decimal("1")) -> "Signal":
        return cls(SignalType.ENTER, side=side, reason=reason, size_mult=Decimal(str(size_mult)))

    @classmethod
    def add(cls, side: Side, reason: str = "", size_mult=Decimal("1")) -> "Signal":
        return cls(SignalType.ADD, side=side, reason=reason, size_mult=Decimal(str(size_mult)))

    @classmethod
    def exit(cls, reason: str = "", price: Optional[Decimal] = None) -> "Signal":
        return cls(SignalType.EXIT, reason=reason, price=price)


_PRICE_STEP = Decimal("0.00001")


def intrabar_exit(candle: Candle, position: Position, stop_loss_pct, take_profit_pct):
    """足の高値/安値を使い、足の途中で損切り・利確の水準に届いたかを判定する。

    終値だけで判定すると、足の途中で大きく逆行しても気付かず、損切り幅を
    大きく超えた価格で決済してしまう。ここでは水準に届いた時点で約定したものとする。

    戻り値: 届いていれば ("stop loss" | "take profit", 約定価格)、届いていなければ None。

    * 始値がすでに水準を越えていたら（窓開け）、水準ではなく始値で約定する。
    * 同じ足で損切りと利確の両方に届いた場合は、どちらが先か分からないので
      不利な方（損切り）を採用する。
    * 0 以下の % は「無効」として扱う。
    """
    entry = position.entry_price
    hundred = Decimal("100")
    sl = Decimal(str(stop_loss_pct))
    tp = Decimal(str(take_profit_pct))
    long_side = position.side is Side.BUY

    if sl > 0:
        stop = entry * (1 - sl / hundred) if long_side else entry * (1 + sl / hundred)
        if long_side and candle.low <= stop:
            return "stop loss", min(candle.open, stop).quantize(_PRICE_STEP)
        if not long_side and candle.high >= stop:
            return "stop loss", max(candle.open, stop).quantize(_PRICE_STEP)

    if tp > 0:
        target = entry * (1 + tp / hundred) if long_side else entry * (1 - tp / hundred)
        if long_side and candle.high >= target:
            return "take profit", max(candle.open, target).quantize(_PRICE_STEP)
        if not long_side and candle.low <= target:
            return "take profit", min(candle.open, target).quantize(_PRICE_STEP)

    return None


class Strategy:
    """戦略の基底クラス。"""

    name = "base"

    def on_candle(self, candle: Candle, position: Optional[Position]) -> Signal:
        """各足ごとに呼ばれる。シグナルを返す。"""
        raise NotImplementedError

    def reset(self) -> None:
        """バックテストを複数回回す際などに内部状態を初期化する。"""
        pass

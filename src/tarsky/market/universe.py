from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from tarsky.domain.models import Instrument, MarketCategory, Ticker


DAY_MS = 86_400_000
STABLECOINS = {"USDT", "USDC", "USDE", "DAI", "FDUSD", "TUSD", "USDS"}


@dataclass(frozen=True)
class EligibilityResult:
    eligible: bool
    reasons: tuple[str, ...]
    spread_bps: Decimal
    turnover_usdt: Decimal


class EligibilityPolicy:
    def __init__(
        self,
        now_ms: int,
        min_listing_age_days: int = 30,
        min_spot_turnover_usdt: Decimal = Decimal("1000000"),
        min_linear_turnover_usdt: Decimal = Decimal("5000000"),
        max_spread_bps: Decimal = Decimal("40"),
    ) -> None:
        self.now_ms = now_ms
        self.min_listing_age_days = min_listing_age_days
        self.min_spot_turnover_usdt = min_spot_turnover_usdt
        self.min_linear_turnover_usdt = min_linear_turnover_usdt
        self.max_spread_bps = max_spread_bps

    def evaluate(
        self,
        instrument: Instrument,
        ticker: Ticker,
        quote_to_usdt: Decimal | None,
    ) -> EligibilityResult:
        reasons: list[str] = []
        conversion = quote_to_usdt or Decimal("0")
        turnover_usdt = ticker.turnover_24h * conversion
        if instrument.status != "Trading":
            reasons.append("not_trading")
        if instrument.is_pre_listing:
            reasons.append("pre_listing")
        if instrument.special_treatment:
            reasons.append("special_treatment")
        if self.now_ms - instrument.launch_time_ms < self.min_listing_age_days * DAY_MS:
            reasons.append("listing_age")
        if conversion <= 0:
            reasons.append("quote_conversion")
        if ticker.spread_bps > self.max_spread_bps:
            reasons.append("spread")
        if instrument.category is MarketCategory.LINEAR:
            if (
                instrument.contract_type != "LinearPerpetual"
                or instrument.settle_coin != "USDT"
            ):
                reasons.append("not_usdt_perpetual")
            if turnover_usdt < self.min_linear_turnover_usdt:
                reasons.append("turnover")
        else:
            if instrument.base_coin in STABLECOINS and instrument.quote_coin in STABLECOINS:
                reasons.append("stable_pair")
            if turnover_usdt < self.min_spot_turnover_usdt:
                reasons.append("turnover")
        return EligibilityResult(
            eligible=not reasons,
            reasons=tuple(reasons),
            spread_bps=ticker.spread_bps,
            turnover_usdt=turnover_usdt,
        )

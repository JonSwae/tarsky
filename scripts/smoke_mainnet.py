from __future__ import annotations

import asyncio
import json
import time
from decimal import Decimal

from tarsky.config import Settings
from tarsky.domain.models import Candidate, Instrument, MarketCategory, Ticker
from tarsky.market.bybit import BybitPublicClient
from tarsky.market.ranking import rank_candidates
from tarsky.market.universe import EligibilityPolicy, STABLECOINS


def quote_rates(
    instruments: list[Instrument],
    tickers: list[Ticker],
) -> dict[str, Decimal]:
    rates = {coin: Decimal("1") for coin in STABLECOINS}
    ticker_map = {
        (ticker.category, ticker.symbol): ticker for ticker in tickers
    }
    for instrument in instruments:
        if instrument.quote_coin != "USDT":
            continue
        ticker = ticker_map.get((instrument.category, instrument.symbol))
        if ticker is not None:
            rates[instrument.base_coin] = ticker.last_price
    return rates


async def scan() -> dict[str, object]:
    settings = Settings()
    async with BybitPublicClient(base_url=settings.bybit_rest_url) as client:
        spot_instruments, linear_instruments, spot_tickers, linear_tickers = (
            await asyncio.gather(
                client.list_instruments(MarketCategory.SPOT),
                client.list_instruments(MarketCategory.LINEAR),
                client.list_tickers(MarketCategory.SPOT),
                client.list_tickers(MarketCategory.LINEAR),
            )
        )

    instruments = [*spot_instruments, *linear_instruments]
    tickers = [*spot_tickers, *linear_tickers]
    ticker_map = {
        (ticker.category, ticker.symbol): ticker for ticker in tickers
    }
    rates = quote_rates(instruments, tickers)
    policy = EligibilityPolicy(
        now_ms=time.time_ns() // 1_000_000,
        min_listing_age_days=settings.min_listing_age_days,
        min_spot_turnover_usdt=settings.min_spot_turnover_usdt,
        min_linear_turnover_usdt=settings.min_linear_turnover_usdt,
        max_spread_bps=settings.max_spread_bps,
    )
    eligible: list[Candidate] = []
    for instrument in instruments:
        ticker = ticker_map.get((instrument.category, instrument.symbol))
        if ticker is None:
            continue
        result = policy.evaluate(
            instrument,
            ticker,
            rates.get(instrument.quote_coin),
        )
        if result.eligible:
            eligible.append(
                Candidate(
                    instrument=instrument,
                    ticker=ticker,
                    turnover_usdt=result.turnover_usdt,
                    spread_bps=result.spread_bps,
                )
            )

    ranked = rank_candidates(eligible, limit=settings.top_candidate_count)
    return {
        "execution_mode": "paper",
        "data_environment": "bybit_mainnet",
        "spot_instruments": len(spot_instruments),
        "linear_instruments": len(linear_instruments),
        "spot_tickers": len(spot_tickers),
        "linear_tickers": len(linear_tickers),
        "eligible_markets": len(eligible),
        "top_candidates": [
            {
                "symbol": candidate.symbol,
                "category": candidate.category.value,
                "turnover_usdt": str(candidate.turnover_usdt),
                "spread_bps": str(candidate.spread_bps),
            }
            for candidate in ranked
        ],
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(scan()), indent=2))

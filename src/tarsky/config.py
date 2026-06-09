from decimal import Decimal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="TARSKY_",
        extra="ignore",
    )

    database_url: str = "sqlite:///./data/tarsky.sqlite3"
    bybit_rest_url: str = "https://api.bybit.com"
    bybit_spot_ws_url: str = "wss://stream.bybit.com/v5/public/spot"
    bybit_linear_ws_url: str = "wss://stream.bybit.com/v5/public/linear"
    paper_only: bool = True
    top_candidate_count: int = 25
    scan_interval_minutes: int = 15
    regime_interval_minutes: int = 240
    min_listing_age_days: int = 30
    min_spot_turnover_usdt: Decimal = Decimal("1000000")
    min_linear_turnover_usdt: Decimal = Decimal("5000000")
    max_spread_bps: Decimal = Decimal("40")
    market_stale_after_seconds: int = 30

    @model_validator(mode="after")
    def enforce_paper_only(self) -> "Settings":
        if not self.paper_only:
            raise ValueError("Tarsky v1 is paper-only")
        if self.top_candidate_count <= 0:
            raise ValueError("top_candidate_count must be positive")
        return self

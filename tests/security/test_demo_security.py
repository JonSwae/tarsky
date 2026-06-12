from pathlib import Path

from tarsky.api import create_app
from tarsky.config import Settings
from tarsky.persistence.database import Database


def test_demo_order_route_is_exact_domain_and_mainnet_routes_do_not_exist():
    demo_source = Path(
        "src/tarsky/market/bybit_demo.py"
    ).read_text(encoding="utf-8")
    database = Database("sqlite+pysqlite:///:memory:")
    app = create_app(
        settings=Settings(database_url="sqlite+pysqlite:///:memory:"),
        database=database,
    )
    routes = {route.path for route in app.routes}

    assert 'DEMO_BASE_URL = "https://api-demo.bybit.com"' in demo_source
    assert "base_url.rstrip(\"/\") != DEMO_BASE_URL" in demo_source
    assert "/api/demo/cycles/execute" in routes
    assert "/api/mainnet/order" not in routes
    assert "/api/exchanges/bybit/order" not in routes


def test_non_secret_demo_models_do_not_define_credentials():
    source = "\n".join(
        Path(path).read_text(encoding="utf-8")
        for path in (
            "src/tarsky/demo/models.py",
            "src/tarsky/persistence/demo.py",
            "src/tarsky/persistence/tables.py",
        )
    ).lower()

    assert "api_key" not in source
    assert "secretstr" not in source
    assert "signature" not in source

import subprocess
from pathlib import Path


def test_private_order_route_is_isolated_to_exact_demo_client():
    sources = {
        path: path.read_text(encoding="utf-8")
        for path in Path("src").rglob("*.py")
    }
    order_route_files = {
        path.as_posix()
        for path, source in sources.items()
        if "/v5/order/create" in source
    }
    demo_source = sources[Path("src/tarsky/market/bybit_demo.py")]

    assert order_route_files == {"src/tarsky/market/bybit_demo.py"}
    assert 'DEMO_BASE_URL = "https://api-demo.bybit.com"' in demo_source
    assert "base_url.rstrip(\"/\") != DEMO_BASE_URL" in demo_source
    assert "api_secret" not in "\n".join(sources.values()).lower()


def test_existing_agent_sources_are_outside_tarsky_git_index():
    tracked = subprocess.check_output(
        [
            "git",
            "-c",
            f"safe.directory={Path.cwd().as_posix()}",
            "ls-files",
        ],
        text=True,
        encoding="utf-8",
    ).splitlines()

    assert all(not path.startswith("../") for path in tracked)

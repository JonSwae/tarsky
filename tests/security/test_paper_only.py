import subprocess
from pathlib import Path


def test_source_contains_no_private_bybit_order_endpoint():
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path("src").rglob("*.py")
    )

    assert "/v5/order/create" not in source
    assert "api_secret" not in source.lower()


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

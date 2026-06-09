from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent_fingerprints import load_manifest, verify


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("config/agents.json"))
    parser.add_argument(
        "--fingerprints",
        type=Path,
        default=Path("config/agent-source-fingerprints.json"),
    )
    args = parser.parse_args()
    expected = json.loads(args.fingerprints.read_text(encoding="utf-8"))
    errors = verify(expected, load_manifest(args.manifest))
    if errors:
        raise SystemExit("\n".join(errors))
    print("agent source fingerprints match")


if __name__ == "__main__":
    main()

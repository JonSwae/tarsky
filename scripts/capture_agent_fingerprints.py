from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent_fingerprints import capture, load_manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("config/agents.json"))
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("config/agent-source-fingerprints.json"),
    )
    args = parser.parse_args()
    payload = capture(load_manifest(args.manifest))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"captured {len(payload['agents'])} agent fingerprints")


if __name__ == "__main__":
    main()

import json
import sys
from pathlib import Path


SCRIPTS = Path("scripts").resolve()
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from agent_fingerprints import load_manifest, verify


def test_agent_source_fingerprints_match():
    expected = json.loads(
        Path("config/agent-source-fingerprints.json").read_text(encoding="utf-8")
    )
    agents = load_manifest(Path("config/agents.json"))

    assert verify(expected, agents) == []

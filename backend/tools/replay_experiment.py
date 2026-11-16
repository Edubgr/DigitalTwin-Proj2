"""Replay an exported experiment JSON offline. No hardware is opened."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replay import replay_session

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python backend/tools/replay_experiment.py sessao.json")
    session = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(replay_session(session), indent=2))

"""Sandbox entrypoint for predicted-crypto-race-01.

The grading sandbox is offline with no environment secrets; the only
scored artefact is PREDICTED.json, the bind-by-receipt file linking this
entry to the live predicted.gg agent (handle splitlock-momentum-qth8).
Copy it byte-for-byte to /output so two sandbox runs produce identical
output. The live bot itself is bot.py and runs on our infrastructure for
the whole race window.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    src = bot_dir / "PREDICTED.json"
    dst = output_dir / "PREDICTED.json"
    try:
        shutil.copyfile(src, dst)
    except OSError as exc:
        print(f"PREDICTED.json could not be copied from {bot_dir}: {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

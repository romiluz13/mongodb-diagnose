#!/usr/bin/env python3
"""python3 -I verify.py CASE_FOLDER: check a copied report against its evidence, offline."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from report import verify  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        verify(Path(sys.argv[1]))
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f"Not consistent: {error}")
    print("Consistent: every report matches evidence.json.")

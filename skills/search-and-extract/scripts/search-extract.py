"""Entry shim for `uv run search-extract.py`.

Dependencies come from pyproject.toml (single source of truth); uv resolves the
parent project automatically when this script is run from skills/search-and-extract/.
"""

import sys
from pathlib import Path

current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))
if str(current_dir) not in sys.path:
    sys.path.insert(0, str(current_dir))

from scripts.main import main

if __name__ == "__main__":
    main()

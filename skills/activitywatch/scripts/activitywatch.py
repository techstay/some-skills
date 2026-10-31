# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "aw-client>=0.5.15",
#     "cyclopts>=4.20.0",
#     "loguru>=0.7.0",
#     "pydantic>=2.0.0",
# ]
# ///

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

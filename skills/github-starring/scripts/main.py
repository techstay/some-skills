# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "tomli_w>=1.0.0",
#     "loguru>=0.7.0",
#     "httpx>=0.27.0",
# ]
# ///

"""
Unified CLI entrypoint for github-starring.
Exposes `lists`, `stars`, `recommend`, and a combined `sync` command.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter

sys.path.insert(0, str(Path(__file__).parent))

import common
import recommend
import star_lists
import stars

app = App(
    name="gh-star",
    help="GitHub Stars & Star Lists manager",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="4.1.0",
)

app.command(star_lists.app, name="lists")
app.command(stars.app, name="stars")
app.command(recommend.app, name="recommend")


@app.command(name="sync")
def cmd_sync(
    *,
    as_json: Annotated[
        bool, Parameter(name=["--json"], help="Output summary as JSON")
    ] = False,
):
    """Sync both stars and lists data to output/*.toml."""
    data = common.sync_all()
    if as_json:
        summary = {
            "generated_at": data["stars"]["generated_at"],
            "total_stars": data["stars"]["total"],
            "total_lists": data["lists"]["total_lists"],
            "total_repos_in_lists": data["lists"]["total_repos_in_lists"],
            "stars_output": str(common.STARS_TOML),
            "lists_output": str(common.LISTS_TOML),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"Synced {data['stars']['total']} stars -> {common.STARS_TOML}")
        print(
            f"Synced {data['lists']['total_lists']} lists ({data['lists']['total_repos_in_lists']} repos) -> {common.LISTS_TOML}"
        )


def main():
    app()


if __name__ == "__main__":
    main()

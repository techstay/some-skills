# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "cyclopts>=4.20.0",
#     "patchright>=1.55.2",
#     "markdown>=3.8.2",
#     "loguru>=0.7.0",
# ]
# ///

"""
Unified CLI Entrypoint for Super Publisher
Provides access to Toutiao (今日头条 / 头条号) publishing capabilities.
"""

import sys
from pathlib import Path

from cyclopts import App

sys.path.insert(0, str(Path(__file__).parent))

# Toutiao Modules
import auth
import publish_article
import publish_weitoutiao

app = App(
    name="super-publisher",
    help="Super Publisher CLI (Toutiao content publisher: WeiTouTiao micro-posts & articles)",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.2.0",
)

# Toutiao Sub-app
toutiao_app = App(
    name="toutiao",
    help="Toutiao (今日头条 / 头条号) Publishing Commands",
    help_flags=["-h", "--help"],
    version_flags=["-v", "--version"],
    version="1.2.0",
)
toutiao_app.command(auth.app, name="auth")
toutiao_app.command(publish_article.app, name="article")
toutiao_app.command(publish_weitoutiao.app, name="weitoutiao")

# Register Platform Sub-app
app.command(toutiao_app, name="toutiao")

# Top-level Aliases for backwards compatibility
app.command(auth.app, name="auth")
app.command(publish_article.app, name="article")
app.command(publish_weitoutiao.app, name="weitoutiao")


def main():
    app()


if __name__ == "__main__":
    main()

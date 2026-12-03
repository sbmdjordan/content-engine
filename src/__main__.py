"""Entry point.

  python -m src mine          scan for ideas, open the web dashboard
  python -m src mine --fast   quicker scan (fewer keyword seeds)
  python -m src serve         open the dashboard without re-scanning
  python -m src seeds         show real YouTube searches to grow your niche list
  python -m src improve <url> post-publish suggestions (coming soon)
"""

import os
import sys

# Emoji / curly-quote titles crash cp1252 on Windows - force UTF-8 output.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main():
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

    import argparse
    parser = argparse.ArgumentParser(prog="content-engine")
    sub = parser.add_subparsers(dest="cmd")

    pm = sub.add_parser("mine", help="Scan for ideas, then open the web dashboard")
    pm.add_argument("--fast", action="store_true", help="Quicker scan (fewer keyword seeds)")
    pm.add_argument("--all", dest="all_seeds", action="store_true", help="Full scan across every keyword seed")

    sub.add_parser("serve", help="Open the web dashboard without re-scanning")

    pi = sub.add_parser("improve", help="Suggestions after posting (coming soon)")
    pi.add_argument("url", help="Your published video URL")

    sub.add_parser("seeds", help="Show real YouTube searches to grow your niche list")

    args = parser.parse_args()

    from . import main as app
    from .config import AppConfig
    cfg = AppConfig(project_root)

    if args.cmd == "mine":
        app.mine(cfg, fast=args.fast, all_seeds=getattr(args, "all_seeds", False))
        from .server import start
        start(cfg)

    elif args.cmd == "serve":
        from .server import start
        start(cfg)

    elif args.cmd == "improve":
        app.improve(cfg, args.url)

    elif args.cmd == "seeds":
        app.expand_seeds(cfg)

    else:
        parser.print_help()


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""Monthly source-health report - free, no LLM/API calls, pure Python + network
fetches. Meant for a local scheduled task (e.g. Windows Task Scheduler), not a paid
cloud job - it needs no API usage.

What this does automatically (mechanical, no judgment needed):
  - refreshes the source-health ledger (a real fetch of every source, same as
    the tool does anyway)
  - reports every source that's broken or gone quiet 90+ days
  - reports every source the user has flagged via the (star) page's flag button
  - reports every topic with 2 or fewer sources feeding it (thin/one-voice)

What this deliberately does NOT do: research or propose new sources. That
needs real judgment - is this source credible, is it actually active, does
its content fit - and that's cheaper and more reliable done by Claude in an
actual session (normal usage, not a separate paid job) than by an unattended
script trying to replicate taste. This report tells you WHERE to point that
effort; it doesn't do the research itself.

Writes data/source_review_latest.md - overwritten each run, so it's always
"what does it look like right now", not a pile of dated files to wade through.
"""
import os
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import AppConfig
from src import feed_out

CLUSTER_LABELS = dict((slug, label) for slug, label, _ in feed_out.CLUSTER_ORDER)


def _notify(title, message):
    """Pops a real Windows notification (Action Center + on-screen balloon) so
    nobody has to remember to open anything: a report nobody is told about
    is a report that never gets read. Best-effort: if this fails for any reason (no desktop session
    active when the task fires, etc.) the report file still gets written -
    this is a nice-to-have on top of that, never the only record."""
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        "$n.Visible = $true; "
        f"$n.BalloonTipTitle = '{title}'; "
        f"$n.BalloonTipText = '{message}'; "
        "$n.ShowBalloonTip(15000); "
        "Start-Sleep -Seconds 16; "
        "$n.Dispose()"
    )
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        print(f"Notification failed (report was still written): {e}")


def _count_sources_per_cluster(cfg):
    counts = {}
    for s in cfg.seeds.get("youtube", []) or []:
        if s.get("type") == "channel":
            counts.setdefault(s.get("cluster", ""), set()).add(s.get("note") or s.get("channel_id", ""))
    for f in cfg.seeds.get("news", []) or []:
        counts.setdefault(f.get("cluster", ""), set()).add(f.get("note") or f.get("feed_url", ""))
    return {k: len(v) for k, v in counts.items()}


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = AppConfig(root)

    print("Refreshing sources (this fetches every feed once - takes a minute)...")
    feed_out._get_items(cfg, force=True)  # populates/updates source_last_seen.json

    stale = feed_out.check_source_health(cfg, silent_days=90)
    flags = feed_out.load_flags(cfg)
    thin = _count_sources_per_cluster(cfg)

    now = datetime.now(timezone.utc)
    lines = [
        f"# Source review - {now.strftime('%Y-%m-%d')}",
        "",
        "Automatic, free, no API calls - detection only. Adding new sources needs "
        "a real Claude Code session (research + judgment), not this script.",
        "",
        "## Possibly dead (90+ days silent, or feed broken)",
    ]
    if stale:
        for s in stale:
            label = CLUSTER_LABELS.get(s["cluster"], s["cluster"])
            lines.append(f"- **{s['source']}** ({label}) - {s['days_silent']} days silent")
    else:
        lines.append("- None. Every source has posted within 90 days.")

    lines += ["", "## Flagged by you (via the ⚐ button on /learn)"]
    if flags:
        for source, meta in sorted(flags.items(), key=lambda kv: -kv[1]["count"]):
            label = CLUSTER_LABELS.get(meta.get("cluster", ""), meta.get("cluster", ""))
            lines.append(f"- **{source}** ({label}) - flagged {meta['count']}x")
    else:
        lines.append("- None flagged since the last review.")

    lines += ["", "## Thin topics (2 or fewer sources - one voice easily dominates)"]
    thin_found = False
    for slug, label, _group in feed_out.CLUSTER_ORDER:
        n = thin.get(slug, 0)
        if n <= 2:
            thin_found = True
            lines.append(f"- **{label}** - {n} source(s)")
    if not thin_found:
        lines.append("- None. Every topic has 3+ distinct sources.")

    lines += [
        "",
        "## Next step",
        "Open this file's questions in a real session and ask Claude to research "
        "candidates for the thin topics + review the flagged/stale sources above "
        "before touching config/sources.yaml. Nothing here has been changed "
        "automatically.",
    ]

    out_path = os.path.join(cfg.data_dir, "source_review_latest.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {out_path}")

    n_thin = sum(1 for s, _, _ in feed_out.CLUSTER_ORDER if thin.get(s, 0) <= 2)
    print(f"{len(stale)} stale, {len(flags)} flagged, {n_thin} thin topics")

    if stale or flags or n_thin:
        _notify(
            "Content Engine: source review ready",
            f"{len(stale)} stale, {len(flags)} flagged, {n_thin} thin topics. "
            "See data/source_review_latest.md",
        )
    else:
        _notify("Content Engine: source review", "All clear this month - nothing to review.")


if __name__ == "__main__":
    main()

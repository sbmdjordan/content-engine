"""The content engine, as a simple flow: mine -> brief -> improve.

mine     find ideas worth making in your niche (ranked list, you pick one)
brief N  turn idea N into a ready-to-record brief (writes to Notion)
improve  after you post, get suggestions for next time (Phase C)

All the ranking machinery (sources, scoring, demand) runs underneath. You only ever
deal with these three verbs.
"""

import json
import os
from dataclasses import asdict

from .models import Candidate, ScoredTopic
from .stages.listen import run_listen
from .stages.score import run_score
from .utils.dedup import DedupCache
from .utils.logger import setup_logger


def _setup(cfg):
    log_cfg = cfg.get("logging", default={}) or {}
    # console stays quiet (WARNING+); the detailed run log goes to the file.
    return setup_logger(
        "content_engine",
        log_file=os.path.join(cfg.root, log_cfg.get("file", "logs/content_engine.log")),
        level=log_cfg.get("level", "INFO"),
        console_level="WARNING",
        max_bytes=log_cfg.get("max_bytes", 10485760),
        backup_count=log_cfg.get("backup_count", 5),
    )


def _ideas_path(cfg):
    return os.path.join(cfg.data_dir, "ideas.json")


# ── mine ──────────────────────────────────────────────────────────────────

def mine(cfg, fast=False, all_seeds=False):
    _setup(cfg)
    dedup = DedupCache(cfg.seen_file)

    if fast:
        max_kw = 4
    elif all_seeds:
        max_kw = None
    else:
        max_kw = cfg.get("run", "seeds_per_run", default=12)

    print("\nScanning your niche for what's working (a few minutes)...\n")
    candidates = run_listen(cfg, dedup, max_keywords=max_kw)
    if not candidates:
        print("No ideas surfaced. Add to your niche list (Sources tab or config/sources.yaml) and try again.")
        return

    ranked = run_score(candidates, cfg, dedup)

    from .llm.client import make_client
    llm = make_client(cfg)
    ttl = cfg.get("dedup", "topic_ttl_days", default=90)
    n_new, n_total = _merge_ideas(cfg, ranked, dedup, ttl, llm)
    dedup.save()   # keep the warmed channel cache; nothing marked as used yet

    # The question bank is a FIXED, hand-agreed set (data/questions.json) - one small list
    # of real founder questions per topic. Auto-mining was scrapped 2026-07-15 (generating
    # questions each run was noise). `mine` no longer touches the bank; the dashboard's
    # add/reject still works, and to change the set you edit questions.json directly.

    print(f"\n  {n_new} new ideas, {n_total} in library. Starting dashboard...\n")


def _merge_ideas(cfg, ranked, dedup, ttl, llm=None):
    """Accumulate ideas across runs instead of overwriting. Dedup by topic fingerprint;
    track first_seen/last_seen, flag what's new this run, mark already-delivered ideas done.
    Nothing is ever dropped - the library grows and you decide what to make."""
    from datetime import date
    today = date.today().isoformat()
    clusters = cfg.get("scoring", "clusters", default={}) or {}

    path = _ideas_path(cfg)
    existing = []
    if os.path.exists(path):
        existing = json.load(open(path, encoding="utf-8")).get("ideas", [])

    by_fp = {}
    for it in existing:
        it["new"] = False                       # anything from a prior run is no longer "new"
        it.setdefault("first_seen", today)
        by_fp[it.get("fingerprint")] = it

    n_new = 0
    for t in ranked:
        d = _topic_to_dict(t)
        fp = d["fingerprint"]
        if fp in by_fp:
            prev = by_fp[fp]
            prev["members"] = d["members"]       # refresh with the latest video data
            prev["score"] = max(prev.get("score", 0), d["score"])
            prev["last_seen"] = today
            if prev.get("cluster") not in clusters:   # heal stale tags after a cluster rename
                prev["cluster"] = d["cluster"]
        else:
            d["first_seen"] = today
            d["last_seen"] = today
            d["new"] = True
            by_fp[fp] = d
            n_new += 1

    # classify the NEW ideas by their actual content (title), so they land in the right
    # cluster rather than inheriting the search seed's cluster (cheap; only the new ones).
    if llm:
        new_ideas = [it for it in by_fp.values() if it.get("new")]
        if new_ideas:
            try:
                from .stages.classify import classify_titles
                tags = classify_titles([it.get("label", "") for it in new_ideas], cfg, llm)
                for it, tag in zip(new_ideas, tags):
                    if tag:
                        it["cluster"] = tag
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"classify new ideas failed: {e}")

    # flag ideas already sent to Notion so the dashboard can show them as done
    for fp, it in by_fp.items():
        it["done"] = dedup.is_topic_seen(fp, ttl)

    # new first, then highest score
    merged = sorted(by_fp.values(), key=lambda i: (not i.get("new"), -i.get("score", 0)))

    os.makedirs(cfg.data_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"ideas": merged}, f, indent=2)
    return n_new, len(merged)


# ── brief / study / make / deliver all run from the web dashboard (src/server.py) ──
# The whole pick-a-concept -> write-brief -> send-to-Notion flow lives in the browser now.


# ── improve (Phase C) ───────────────────────────────────────────────────────

def improve(cfg, url):
    print("\n'improve' switches on once you've published a few videos.")
    print("It will pull your video's views, retention, and comments, then give you concrete")
    print("fixes for the next one, and learn what actually works for you over time.")
    print(f"\n(noted for later: {url})")


# ── seeds helper ────────────────────────────────────────────────────────────

def expand_seeds(cfg):
    from .demand import youtube_suggest
    seeds = [s for s in (cfg.seeds.get("youtube", []) or []) if s.get("type") == "keyword"]
    print("Real YouTube searches in your niche (add good ones via the Sources tab or config/sources.yaml):\n")
    for s in seeds:
        print(f"  {s.get('query')}")
        for phrase in youtube_suggest(s.get("query", ""), max_results=6):
            print(f"     {phrase}")
        print()


# ── helpers ─────────────────────────────────────────────────────────────────

_TAGS = {"youtube": "video", "search": "search", "news": "news", "comments": "comments"}


def _tag(t):
    return _TAGS.get(_src(t), _src(t) or "idea")


def _src(t):
    return (t.top.source if t.top else "").lower()



def _why(t):
    top = t.top
    s = (top.source if top else "").lower()
    if s == "youtube":
        ch = top.channel_title or "the channel"
        return f"{top.outlier_ratio}x over {ch}'s usual views"
    if s == "search":
        return "people are searching this on YouTube"
    if s == "news":
        return "trending in the news now"
    if s == "comments":
        return "people keep asking this in the comments"
    return ""


def _topic_to_dict(t):
    d = {k: getattr(t, k) for k in
         ("label", "fingerprint", "cluster", "score", "signal_score", "cluster_weight")}
    d["members"] = [asdict(c) for c in t.members]
    return d


def _topic_from_dict(d):
    members = [Candidate(**m) for m in d.get("members", [])]
    return ScoredTopic(
        label=d["label"], fingerprint=d["fingerprint"], cluster=d["cluster"],
        score=d.get("score", 0), signal_score=d.get("signal_score", 0),
        cluster_weight=d.get("cluster_weight", 0),
        members=members,
    )

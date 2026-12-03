"""Combined RSS/webpage output - the personal reading feed, separate from video-idea mining.

Two output formats share one underlying item cache:
  - GET /feed.xml   - RSS 2.0, for a real feed-reader app
  - GET /learn      - a plain webpage, one click straight to each source, no
                       reading-pane layer in between (built 2026-08-31 because the
                       RSS-reader-app click-through was too slow)

Pulls two things only:
  - named YouTube channels' own public feed (no API key, no quota cost)
  - the real news/newsletter RSS feeds in sources.yaml

Deliberately EXCLUDES:
  - the generic keyword-search seeds in sources.yaml (those exist to spot outlier
    videos for the video-idea side of this tool - no fixed publisher, not something
    to subscribe to as a reading habit)
  - the "manual" no-feed sources (nothing exists to poll; see the Sources tab -
    that's a bookmark list, it will never appear here)

Cached to disk with a TTL so neither output refetches ~51 feeds on every request.
"""

import calendar
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html import escape as html_escape
from xml.sax.saxutils import escape as xml_escape

import feedparser

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 30 * 60
PER_SOURCE_CAP = 12     # one very active source shouldn't drown out the rest of ITS topic
PER_CLUSTER_CAP = 20    # and one very active topic shouldn't drown out the other 11

CLUSTER_ORDER = [
    ("positioning-messaging", "Positioning & messaging", "Sharpen the pitch"),
    ("organic-content", "Content & organic", "Get attention"),
    ("seo", "SEO", "Get attention"),
    ("paid-ads", "Paid ads", "Get attention"),
    ("outbound-sales", "Outbound & sales", "Win the deal"),
    ("retention-lifecycle", "Retention & lifecycle", "Keep customers"),
    ("systems-automation", "Systems & automation", "The method"),
    ("team-hiring", "Team & hiring", "Operations"),
    ("industry-news", "Industry news", "Industry & context"),
    ("company-breakdowns", "Company breakdowns", "Industry & context"),
    ("founder-interviews", "Founder interviews", "Industry & context"),
    ("psychology-persuasion", "Psychology & persuasion", "The science underneath"),
]


def _entry_date(entry):
    """Original publish time only - never falls back to an edit timestamp. None if
    the feed genuinely doesn't expose one (matches the rule already used in news.py)."""
    t = entry.get("published_parsed")
    if not t:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    except Exception:
        return None


# A handful of feeds expose a genuinely unusable publisher title in their own XML
# (checked by hand) - override just those rather than trying to parse a clean short
# name out of sources.yaml's `note` field, which is a documentation string (can run
# to a full paragraph), not a display label.
_BAD_FEED_TITLES = {"Blog - English": "Baremetrics"}


def _fetch_one(url, note, cluster):
    # YouTube's unofficial feed bridge genuinely 404s/500s intermittently for a
    # channel whose own page is live and fine (confirmed by hand, 2026-08-31 -
    # not a bad channel_id, not User-Agent blocking, not rate-limiting that a
    # delay clears). One retry after a short pause recovers a real fraction of
    # these; a source that's still down after two tries is treated as down,
    # not silently invisible.
    parsed = None
    for attempt in range(2):
        try:
            parsed = feedparser.parse(url)
        except Exception as e:
            logger.warning(f"feed_out: {note or url} failed: {e}")
            return []
        if parsed.entries or not getattr(parsed, "bozo", False):
            break
        if attempt == 0:
            time.sleep(2)
    if parsed is None or (not parsed.entries and getattr(parsed, "bozo", False)):
        logger.warning(f"feed_out: {note or url} returned no entries after retry (status={parsed.get('status') if parsed else '?'})")
        return []
    # the feed's own publisher title is naturally a short, clean name written by the
    # source itself - prefer it (matches the priority already used in sources/news.py).
    # `note` is a documentation string in this file, not a display label, so it's only
    # the LAST resort alongside the raw URL, for a bare feed_url with no title at all.
    feed_title = (parsed.feed or {}).get("title", "")
    feed_title = _BAD_FEED_TITLES.get(feed_title, feed_title)
    source_name = feed_title or note or url
    items = []
    for e in parsed.entries[:PER_SOURCE_CAP]:
        title = (e.get("title") or "").strip()
        link = e.get("link") or ""
        if not title or not link:
            continue
        summary = (e.get("summary") or "").strip()
        if len(summary) > 500:
            summary = summary[:500] + "..."
        dt = _entry_date(e)
        items.append({
            "title": title, "link": link, "summary": summary,
            "published": dt.isoformat() if dt else None,
            "source": source_name, "cluster": cluster,
        })
    return items


def _gather(cfg):
    tasks = []
    for s in cfg.seeds.get("youtube", []) or []:
        if s.get("type") != "channel":
            continue  # keyword seeds feed the video-idea side, not this
        cid = s.get("channel_id", "")
        if not cid:
            continue
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
        tasks.append((url, s.get("note"), s.get("cluster", "")))
    for f in cfg.seeds.get("news", []) or []:
        url = f.get("feed_url", "")
        if not url:
            continue
        tasks.append((url, f.get("note"), f.get("cluster", "")))

    items = []
    # Lowered from 12, 2026-08-31 - a burst of 12 concurrent requests to YouTube's
    # own unofficial feed bridge (youtube.com/feeds/videos.xml) got a real fraction
    # of channels 404/500ing, confirmed by re-testing the exact same channels at
    # lower concurrency and sequentially. This machine's IP was also hammering that
    # endpoint hard this session (repeated force-refreshes while testing), which
    # likely made it worse and may take a while to clear on its own - gentler load
    # going forward is the actual fix, not just this session's symptom.
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(_fetch_one, url, note, cluster): (note or url) for url, note, cluster in tasks}
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                items.extend(fut.result())
            except Exception as e:
                logger.warning(f"feed_out: {name} raised: {e}")

    # Update the persistent per-source health ledger from the RAW fetch (every
    # item any source produced this run), before any capping/balancing throws
    # some of it away - see _update_source_last_seen for why this has to happen
    # here and not on the capped result.
    _update_source_last_seen(cfg, items)

    # Cap PER CLUSTER, not with one flat age/count cutoff across everything. A blanket
    # "last 45 days" cutoff silently zeroed out perfectly good quarterly-posting blogs
    # (Churnkey, Baremetrics) just because they don't publish weekly, and a single
    # global item cap let the highest-frequency sources (YouTube Shorts channels,
    # TechCrunch) crowd out quieter topics entirely - the opposite of what a topic-
    # balanced learning feed needs. Freshness is handled by PER_SOURCE_CAP (each
    # source's own N latest, whatever their age) + this per-cluster cap; there is no
    # separate blanket age filter.
    by_cluster = {}
    for it in items:
        by_cluster.setdefault(it["cluster"], []).append(it)

    capped = []
    for cluster_items in by_cluster.values():
        capped.extend(_balance_cluster(cluster_items, PER_CLUSTER_CAP))

    capped.sort(key=lambda it: it["published"] or "", reverse=True)
    return capped


def _update_source_last_seen(cfg, raw_items):
    """Persistent ledger (data/source_last_seen.json) of each source's most
    recent known post date, built from the RAW fetch (every source, every item,
    before per-cluster balancing throws most of it away) and only ever moved
    FORWARD - a transient fetch failure this run (YouTube 404ing a channel that
    posted fine last week) can never regress or erase what a previous
    successful run already confirmed. This is what check_source_health reads.
    The bug this fixes: reading health off the capped/balanced item list
    flagged Practical Prospecting as 438 days silent when it had been verified
    alive and posting weekly hours earlier the same session - it had simply
    been crowded out of its cluster's selection that particular pull, which is
    not the same thing as the source being dead."""
    path = os.path.join(cfg.data_dir, "source_last_seen.json")
    ledger = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            ledger = json.load(f)
    for it in raw_items:
        if not it.get("published"):
            continue
        src = it["source"]
        prev = ledger.get(src, {}).get("last_seen")
        if prev is None or it["published"] > prev:
            ledger[src] = {"last_seen": it["published"], "cluster": it["cluster"]}
    os.makedirs(cfg.data_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=0)
    return ledger


def _balance_cluster(cluster_items, cap):
    """Give every source in this topic a fair minimum share of the cap, rather
    than a flat recency sort - which let a single prolific source (posting daily)
    crowd out a quieter one (posting monthly) even when both had plenty of good
    content, just because the prolific one's items were always more recent.
    Found 2026-08-31: 11 of 12 topics were 50%+ one voice, several
    100%. Every source gets max(2, cap // n_sources) guaranteed; only genuinely
    spare cap (a source with less than its quota) goes to whoever has more."""
    by_source = {}
    for it in cluster_items:
        by_source.setdefault(it["source"], []).append(it)
    for its in by_source.values():
        its.sort(key=lambda it: it["published"] or "", reverse=True)

    n = len(by_source)
    if n == 0:
        return []
    quota = max(2, cap // n)

    chosen, leftover = [], []
    for its in by_source.values():
        chosen.extend(its[:quota])
        leftover.extend(its[quota:])

    if len(chosen) < cap:
        leftover.sort(key=lambda it: it["published"] or "", reverse=True)
        chosen.extend(leftover[: cap - len(chosen)])

    chosen.sort(key=lambda it: it["published"] or "", reverse=True)
    return chosen[:cap]


def _get_items(cfg, force=False):
    """Rebuild-if-stale, cached to data/feed_items_cache.json. Both /feed.xml and
    /learn read through here so a request to either doesn't force a refetch of
    ~51 feeds for the other. Returns a list of item dicts (published as ISO string
    or None - callers parse it back to a datetime only where they need to)."""
    cache_path = os.path.join(cfg.data_dir, "feed_items_cache.json")
    if not force and os.path.exists(cache_path):
        age = time.time() - os.path.getmtime(cache_path)
        if age < CACHE_TTL_SECONDS:
            with open(cache_path, encoding="utf-8") as f:
                return json.load(f)
    items = _gather(cfg)
    os.makedirs(cfg.data_dir, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    logger.info(f"feed_out: rebuilt, {len(items)} items")
    return items


# ── favorites (save/star) ────────────────────────────────────────────────────
# A link is the id - simple, stable, and every item already has one. Independent
# of the item cache/TTL: a saved item stays saved even after it ages out of the
# day's pull, since the point is "keep this", not "keep this while it's still
# on the front page".

def _favorites_path(cfg):
    return os.path.join(cfg.data_dir, "learn_favorites.json")


def load_favorites(cfg):
    path = _favorites_path(cfg)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def toggle_favorite(cfg, link, item=None):
    """Adds `link` to favorites (using the fields on `item`) if not already
    saved, else removes it. Returns the new state: True if now saved."""
    favs = load_favorites(cfg)
    now_saved = link not in favs
    if now_saved:
        favs[link] = {
            "title": (item or {}).get("title", ""),
            "source": (item or {}).get("source", ""),
            "cluster": (item or {}).get("cluster", ""),
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }
    else:
        del favs[link]
    os.makedirs(cfg.data_dir, exist_ok=True)
    with open(_favorites_path(cfg), "w", encoding="utf-8") as f:
        json.dump(favs, f, ensure_ascii=False, indent=0)
    return now_saved


# ── source flags (the pruning signal) ───────────────────────────────────────
# Goal, 2026-08-31: sources that aren't giving anything useful should be
# taken away. A dead/broken feed is detectable automatically (see
# check_source_health below); "alive, on-topic, just not useful to me" is
# pure taste and there's no way to infer it except him saying so. This is
# that "say so" made as cheap as the star button - one click on a source
# name, not a written complaint each time.

def _flags_path(cfg):
    return os.path.join(cfg.data_dir, "learn_source_flags.json")


def load_flags(cfg):
    path = _flags_path(cfg)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def flag_source(cfg, source, cluster):
    """Increments a flag count for `source`. Never auto-removes anything -
    flags are a signal for the next source-health review to act on, not a
    silent trigger. Returns the new count."""
    flags = load_flags(cfg)
    entry = flags.setdefault(source, {"cluster": cluster, "count": 0, "flagged_at": []})
    entry["count"] += 1
    entry["flagged_at"].append(datetime.now(timezone.utc).isoformat())
    os.makedirs(cfg.data_dir, exist_ok=True)
    with open(_flags_path(cfg), "w", encoding="utf-8") as f:
        json.dump(flags, f, ensure_ascii=False, indent=0)
    return entry["count"]


def check_source_health(cfg, silent_days=90):
    """Every source's most recent CONFIRMED post age, from the persistent
    source_last_seen.json ledger (see _update_source_last_seen) - not the
    capped/balanced item cache, which can legitimately omit a source's newest
    item without that source being remotely dead (this was a real bug, found
    and fixed 2026-08-31 - see the ledger's own docstring). A source silent for
    `silent_days`+ is reported as likely dead; nothing here removes anything,
    it only reports. Meant to be read before any source.yaml edit, not wired
    to auto-delete - a quiet source can still be a good one (Churnkey/
    Baremetrics post every 2-4 months and are fine)."""
    path = os.path.join(cfg.data_dir, "source_last_seen.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        ledger = json.load(f)

    now = datetime.now(timezone.utc)
    stale = []
    for source, meta in ledger.items():
        try:
            dt = datetime.fromisoformat(meta["last_seen"])
        except Exception:
            continue
        age = (now - dt).days
        if age >= silent_days:
            stale.append({"source": source, "cluster": meta.get("cluster", ""), "days_silent": age})
    stale.sort(key=lambda s: -s["days_silent"])
    return stale


def _is_video(link):
    """True for a YouTube video/short link. Used to tag every item Video/Article,
    since neither output format has a separate "type" column to put this in."""
    return "youtube.com/watch" in link or "youtube.com/shorts" in link or "youtu.be/" in link


def _parsed_date(it):
    if not it.get("published"):
        return None
    try:
        return datetime.fromisoformat(it["published"])
    except Exception:
        return None


# ── RSS 2.0 output ────────────────────────────────────────────────────────────

def _cdata(text):
    """Wrap in CDATA so a reader renders any embedded HTML (e.g. YouTube's thumbnail
    <img> in its description) instead of showing escaped tags as literal text. Splits
    on the one sequence CDATA can't contain."""
    return "<![CDATA[" + (text or "").replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _to_rss(items):
    now_str = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0"><channel>',
        "<title>Learning Feed</title>",
        "<link>http://localhost:5001/learn</link>",
        "<description>GTM learning feed: named creators and publications only, "
        "no video-idea-mining search noise.</description>",
        f"<lastBuildDate>{now_str}</lastBuildDate>",
    ]
    for it in items:
        dt = _parsed_date(it)
        pub = (dt or datetime.now(timezone.utc)).strftime("%a, %d %b %Y %H:%M:%S GMT")
        type_tag = "\U0001F3A5 Video" if _is_video(it["link"]) else "\U0001F4F0 Article"
        title = xml_escape(f'[{type_tag}] [{it["source"]}] {it["title"]}')
        parts.append(
            "<item>"
            f"<title>{title}</title>"
            f"<link>{xml_escape(it['link'])}</link>"
            f"<guid>{xml_escape(it['link'])}</guid>"
            f"<pubDate>{pub}</pubDate>"
            f"<category>{xml_escape(it['cluster'])}</category>"
            f"<description>{_cdata(it['summary'])}</description>"
            "</item>"
        )
    parts.append("</channel></rss>")
    return "\n".join(parts)


def build_feed_xml(cfg, force=False):
    """Returns the RSS 2.0 XML string, built from the shared item cache."""
    items = _get_items(cfg, force=force)
    return _to_rss(items)


# ── plain webpage output ────────────────────────────────────────────────────

def _fresh_label(dt, now):
    if dt is None:
        return "undated"
    days = (now - dt).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 14:
        return f"{days}d ago"
    return f"{days // 7}w ago"


def _star_button(link, item):
    return (
        '<button class="star-btn" data-link="' + html_escape(link, quote=True) + '"'
        ' data-title="' + html_escape(item.get("title", ""), quote=True) + '"'
        ' data-source="' + html_escape(item.get("source", ""), quote=True) + '"'
        ' data-cluster="' + html_escape(item.get("cluster", ""), quote=True) + '"'
        ' title="Save" onclick="toggleStar(event, this)">☆</button>'
    )


def _flag_button(source, cluster):
    return (
        '<button class="flag-btn" data-source="' + html_escape(source, quote=True) + '"'
        ' data-cluster="' + html_escape(cluster, quote=True) + '"'
        ' title="Not useful - flag this source" onclick="flagSource(event, this)">&#9873;</button>'
    )


def _item_row(it, now, saved_links):
    dt = _parsed_date(it)
    fresh = _fresh_label(dt, now)
    is_new = dt is not None and (now - dt).days <= 1
    dot = '<span class="dot"></span>' if is_new else ""
    vid = _is_video(it["link"])
    badge = '<span class="type-badge video">Video</span>' if vid else '<span class="type-badge article">Article</span>'
    starred = " starred" if it["link"] in saved_links else ""
    star = _star_button(it["link"], it).replace('class="star-btn"', f'class="star-btn{starred}"')
    if starred:
        star = star.replace("☆", "★")
    flag = _flag_button(it["source"], it["cluster"])
    return f"""
              <li class="item">
                {star}
                <a class="item-link" href="{html_escape(it['link'])}" target="_blank" rel="noopener">
                  <span class="item-title-row">{badge}<span class="item-title">{html_escape(it['title'])}</span></span>
                  <span class="item-meta">{dot}<span class="item-source">{html_escape(it['source'])}</span><span class="item-sep">&middot;</span><span class="item-fresh">{html_escape(fresh)}</span></span>
                </a>
                {flag}
              </li>"""


def _to_html(items, cfg):
    now = datetime.now(timezone.utc)
    by_cluster = {}
    for it in items:
        by_cluster.setdefault(it["cluster"], []).append(it)

    total = len(items)
    video_n = sum(1 for it in items if _is_video(it["link"]))
    article_n = total - video_n
    sources_n = len(set(it["source"] for it in items))
    updated_str = now.strftime("%d %b %Y, %H:%M UTC")

    favorites = load_favorites(cfg)
    saved_links = set(favorites.keys())

    saved_section = ""
    if favorites:
        saved_sorted = sorted(favorites.items(), key=lambda kv: kv[1].get("saved_at", ""), reverse=True)
        saved_rows = []
        for link, meta in saved_sorted:
            fake_item = {"title": meta.get("title", ""), "link": link,
                         "source": meta.get("source", ""), "cluster": meta.get("cluster", "")}
            star = _star_button(link, fake_item).replace('class="star-btn"', 'class="star-btn starred"').replace("☆", "★")
            saved_rows.append(f"""
              <li class="item">
                {star}
                <a class="item-link" href="{html_escape(link)}" target="_blank" rel="noopener">
                  <span class="item-title-row"><span class="item-title">{html_escape(meta.get('title',''))}</span></span>
                  <span class="item-meta"><span class="item-source">{html_escape(meta.get('source',''))}</span></span>
                </a>
              </li>""")
        saved_section = f"""
          <section class="topic saved-topic" id="saved">
            <div class="topic-head">
              <span class="topic-eyebrow">Your picks</span>
              <h2 class="topic-title">&#9733; Saved<span class="topic-count">{len(favorites)}</span></h2>
            </div>
            <ul class="item-list">{''.join(saved_rows)}</ul>
          </section>"""

    sections = []
    for slug, label, group in CLUSTER_ORDER:
        lst = by_cluster.get(slug, [])
        if not lst:
            continue
        rows = [_item_row(it, now, saved_links) for it in lst]
        # Source transparency (why some things are in here and some are not) - the
        # exact voices feeding this topic, right where the reader is looking, not
        # buried in a config file.
        src_counts = {}
        for it in lst:
            src_counts[it["source"]] = src_counts.get(it["source"], 0) + 1
        src_line = ", ".join(f"{html_escape(s)} ({n})" for s, n in sorted(src_counts.items(), key=lambda kv: -kv[1]))
        sections.append(f"""
          <section class="topic" id="{slug}">
            <div class="topic-head">
              <span class="topic-eyebrow">{html_escape(group)}</span>
              <h2 class="topic-title">{html_escape(label)}<span class="topic-count">{len(lst)}</span></h2>
            </div>
            <p class="topic-sources">Sources: {src_line}</p>
            <ul class="item-list">{''.join(rows)}</ul>
          </section>""")

    return f"""<!doctype html>
<html data-theme="light"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Learning Feed</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Baloo+2:wght@500;700;800&family=Quicksand:wght@500;600;700&display=swap">
<style>
  :root {{
    --bg: #faf8f3; --surface: #ffffff; --surface-2: #f2ede2;
    --ink: #001026; --ink-dim: #5c6b78; --ink-faint: #93a0ab;
    --accent: #113a1e; --accent-pop: #1f8a56;
    --border: rgba(0,16,38,0.10); --border-soft: rgba(0,16,38,0.06);
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink); font-family:'Quicksand',ui-sans-serif,sans-serif; }}
  h1,h2,.topic-eyebrow {{ font-family:'Baloo 2',ui-sans-serif,sans-serif; }}
  .wrap {{ max-width:760px; margin:0 auto; padding:40px 20px 96px; }}
  .masthead {{ display:flex; flex-direction:column; gap:4px; margin-bottom:20px; }}
  .masthead-eyebrow {{ font-size:12px; letter-spacing:.08em; text-transform:uppercase; color:var(--accent-pop); font-weight:700; }}
  .masthead-name {{ font-size:clamp(26px,5vw,34px); font-weight:700; margin:0; }}
  .masthead-sub {{ color:var(--ink-dim); font-size:14px; }}
  .stats {{ display:flex; gap:16px; margin:18px 0 28px; font-size:13px; color:var(--ink-dim); flex-wrap:wrap; }}
  .stats b {{ color:var(--ink); font-family:'Baloo 2',sans-serif; }}
  .refresh {{ font-size:12.5px; color:var(--accent-pop); text-decoration:none; border:1px solid var(--border); padding:4px 10px; border-radius:6px; }}
  .topic {{ margin-bottom:30px; }}
  .topic-head {{ display:flex; align-items:baseline; justify-content:space-between; border-bottom:2px solid var(--accent); padding-bottom:6px; margin-bottom:2px; }}
  .topic-eyebrow {{ font-size:11px; letter-spacing:.07em; text-transform:uppercase; color:var(--ink-faint); font-weight:600; }}
  .topic-title {{ font-size:18px; font-weight:700; margin:2px 0 0; display:flex; align-items:center; gap:8px; }}
  .topic-count {{ font-size:11.5px; font-weight:700; color:var(--ink-dim); background:var(--surface-2); border-radius:999px; padding:1px 8px; }}
  .item-list {{ list-style:none; margin:0; padding:0; }}
  .item {{ display:flex; align-items:flex-start; gap:2px; border-bottom:1px solid var(--border-soft); }}
  .item:last-child {{ border-bottom:none; }}
  .item-link {{ flex:1; display:flex; flex-direction:column; gap:3px; padding:10px 4px; text-decoration:none; color:inherit; border-radius:6px; min-width:0; }}
  .item-link:hover {{ background:var(--surface-2); }}
  .item-title-row {{ display:flex; align-items:baseline; gap:7px; }}
  .item-title {{ font-size:14px; font-weight:600; line-height:1.4; }}
  .type-badge {{ flex:none; font-size:10px; font-weight:700; letter-spacing:.04em; text-transform:uppercase; padding:1px 6px; border-radius:4px; transform:translateY(-1px); }}
  .type-badge.video {{ background:rgba(17,58,30,.14); color:var(--accent-pop); }}
  .type-badge.article {{ background:var(--surface-2); color:var(--ink-dim); border:1px solid var(--border); }}
  .item-meta {{ display:flex; align-items:center; gap:6px; font-size:12px; color:var(--ink-dim); }}
  .item-sep {{ color:var(--ink-faint); }}
  .dot {{ width:6px; height:6px; border-radius:50%; background:var(--accent-pop); display:inline-block; }}
  .topic-sources {{ font-size:11.5px; color:var(--ink-faint); margin:6px 4px 8px; line-height:1.5; }}
  .star-btn {{ flex:none; width:34px; height:34px; margin-top:6px; border:none; background:none; cursor:pointer; font-size:18px; color:var(--ink-faint); border-radius:6px; }}
  .star-btn:hover {{ background:var(--surface-2); color:var(--accent-pop); }}
  .star-btn.starred {{ color:#c99a2e; }}
  .saved-topic .topic-head {{ border-bottom-color:#c99a2e; }}
  .flag-btn {{ flex:none; width:28px; height:28px; margin-top:8px; border:none; background:none; cursor:pointer; font-size:13px; color:var(--ink-faint); border-radius:6px; opacity:.2; }}
  .item:hover .flag-btn {{ opacity:.55; }}
  .flag-btn:hover {{ opacity:1 !important; background:var(--surface-2); color:#a4622a; }}
  .flag-btn.flagged {{ opacity:1; color:#a4622a; }}
</style>
</head><body>
<div class="wrap">
  <header class="masthead">
    <span class="masthead-eyebrow">Learning Feed</span>
    <h1 class="masthead-name">Read this, don't scroll a reader app</h1>
    <p class="masthead-sub">Every title links straight to the source - one click, nothing in between. Click the star to save something for later. Updated {updated_str}.</p>
  </header>
  <div class="stats">
    <span><b>{total}</b> items</span>
    <span><b>{sources_n}</b> sources</span>
    <span><b>{video_n}</b> video &middot; <b>{article_n}</b> article</span>
    <a class="refresh" href="#saved">&#9733; Saved ({len(favorites)})</a>
    <a class="refresh" href="/learn?refresh=1">Refresh now</a>
  </div>
  {saved_section}
  {''.join(sections)}
</div>
<script>
function toggleStar(ev, btn) {{
  ev.preventDefault();
  ev.stopPropagation();
  fetch('/api/learn/favorite', {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{
      link: btn.dataset.link, title: btn.dataset.title,
      source: btn.dataset.source, cluster: btn.dataset.cluster,
    }})
  }})
  .then(r => r.json())
  .then(data => {{
    btn.textContent = data.saved ? '\\u2605' : '\\u2606';
    btn.classList.toggle('starred', data.saved);
  }})
  .catch(() => {{ /* leave the button as-is, nothing broke visibly */ }});
}}
function flagSource(ev, btn) {{
  ev.preventDefault();
  ev.stopPropagation();
  fetch('/api/learn/flag-source', {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{ source: btn.dataset.source, cluster: btn.dataset.cluster }})
  }})
  .then(r => r.json())
  .then(data => {{
    btn.classList.add('flagged');
    btn.title = 'Flagged (' + data.count + ')';
  }})
  .catch(() => {{}});
}}
</script>
</body></html>"""


def build_feed_html(cfg, force=False):
    """Returns a plain webpage - one click from headline straight to the source,
    no reading-pane layer. Built 2026-08-31 as the alternative to the RSS-reader-
    app experience, which took too many clicks for what it delivered."""
    items = _get_items(cfg, force=force)
    return _to_html(items, cfg)

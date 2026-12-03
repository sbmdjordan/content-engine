"""Local web server for the content engine.

Single-page app: ideas browser + in-page workshop tabs (multiple concurrent).
Started by 'mine'. Everything happens in the browser. Ctrl+C to stop.
"""

import html
import json
import logging
import os
import re
from dataclasses import asdict

from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.utils import secure_filename

logger = logging.getLogger(__name__)

PORT = 5001


def _require_tool_password():
    """Gate the whole app behind one shared password via HTTP Basic Auth, so the
    deployed instance is private to its owner. TOOL_PASSWORD unset (local dev) =
    gate open."""
    tool_password = os.environ.get("TOOL_PASSWORD")
    if not tool_password:
        return None
    auth = request.authorization
    if not auth or auth.password != tool_password:
        return Response(
            "Authentication required.", 401,
            {"WWW-Authenticate": 'Basic realm="Content Engine"'},
        )
    return None

CLUSTER_COLOR = {
    # current 12-topic list (Growth, Operations, Industry & context,
    # Underlying craft), locked 2026-07-15
    "positioning-messaging": "#6f3f8a",
    "organic-content":      "#2f6f8f",
    "seo":                  "#7a5c2e",
    "paid-ads":             "#8a3030",
    "outbound-sales":       "#2f7a6f",
    "retention-lifecycle":  "#8a3f6f",
    "systems-automation":   "#1f6f43",
    "team-hiring":          "#4a6f3a",
    "industry-news":        "#3f6f8a",
    "company-breakdowns":   "#7a4a2f",
    "founder-interviews":   "#6f6f2f",
    "psychology-persuasion": "#8a2f5f",
    # legacy (until reclassified) so old-tagged ideas/questions still colour correctly.
    # These are the retired 14-cluster GTM slugs plus older short names - NOT in pickers.
    "content-social":       "#2f6f8f",
    "seo-ai-search":        "#7a5c2e",
    "email-lifecycle":      "#5f3f8a",
    "offer-pricing-packaging": "#5f8a3f",
    "outbound-cold-email":  "#2f7a6f",
    "sales-closing":        "#7a4a2f",
    "gtm-distribution":     "#3f6f8a",
    "partnerships":         "#6f6f2f",
    "onboarding-activation": "#8a6f3f",
    "retention-success":    "#8a3f6f",
    "ai-automation-gtm":    "#1f6f43",
    "content":            "#2f6f8f",
    "ads":                "#8a3030",
    "email":              "#5f3f8a",
    "branding-messaging": "#8a5f3f",
    "positioning":        "#6f3f8a",
    "sales-process":      "#2f7a6f",
    "distribution":       "#3f6f8a",
    "onboarding":         "#8a6f3f",
    "retention":          "#8a3f6f",
    "gtm-systems":        "#1f6f43",
    "ai-gtm-systems":     "#1f6f43",
    "content-creation":   "#2f6f8f",
    "email-marketing":    "#5f3f8a",
    "lifecycle":          "#8a3f6f",
    "marketing":          "#8a7a2f",
    "pricing-packaging":  "#5f8a3f",
}
# the 12 CURRENT topic keys, in topic order (drives dropdowns; legacy keys above
# stay out of pickers entirely - they only exist so old-tagged data still colours right)
CLUSTERS = [
    "positioning-messaging", "organic-content", "seo", "paid-ads",
    "outbound-sales", "retention-lifecycle", "systems-automation",
    "team-hiring", "industry-news", "company-breakdowns",
    "founder-interviews", "psychology-persuasion",
]
SOURCE_LABEL = {
    "youtube": "video", "search": "search", "news": "news",
    "comments": "comments", "autocomplete": "search",
}

# ── in-memory state (single-user local tool) ─────────────────────────────────
_study_cache = {}    # n -> StudyResult
_research_cache = {}  # n -> deep research dict
_package_cache = {}  # n -> Package
_winners_cache = {}  # n -> {winners, pattern, niche_convention} (vision curation, cached per idea)


def _all_winners(ideas, cap=14):
    """Gather the best-performing thumbnails across the WHOLE library, any topic.
    Thumbnail DESIGN transfers across topics (an SEO winner models a cold-email video),
    so we don't restrict to the idea's own cluster. Deduped by URL and channel, strongest
    outliers first; vision curation then keeps only the deliberately-designed ones."""
    rows = []
    for it in ideas:
        for m in (it.get("members") or []):
            if m.get("thumbnail_url"):
                rows.append(m)
    rows.sort(key=lambda m: m.get("outlier_ratio", 0), reverse=True)
    seen_url, seen_ch, out = set(), set(), []
    for m in rows:
        u, ch = m.get("thumbnail_url"), m.get("channel_title", "")
        if u in seen_url or (ch and ch in seen_ch):
            continue
        seen_url.add(u)
        if ch:
            seen_ch.add(ch)
        out.append({"thumb": u, "title": m.get("title", ""),
                    "outlier": m.get("outlier_ratio", 0), "channel": ch, "url": m.get("url", "")})
        if len(out) >= cap:
            break
    return out


# ── workshop item resolution (ideas + questions share one pipeline) ──────────

_topic_cache = {}  # item id (str) -> ScoredTopic


def _questions_bank(cfg):
    from .questions import QuestionBank
    return QuestionBank(os.path.join(cfg.data_dir, "questions.json"))


def _question_topic(qtext, cluster, cfg):
    """Turn a question into a studiable topic by searching YouTube for examples."""
    from .models import Candidate, ScoredTopic
    from .utils.dedup import DedupCache
    from vendor.youtube.api_client import YTDLPClient
    from vendor.youtube.search import VideoSearcher
    try:
        client = YTDLPClient(
            min_delay=cfg.get("rate_limit", "scraper_min_delay", default=2.0),
            max_delay=cfg.get("rate_limit", "scraper_max_delay", default=5.0))
        n = cfg.get("study", "examples_per_topic", default=3)
        results = VideoSearcher(client).search(qtext, max_results=n + 2, days_lookback=365)
    except Exception as e:
        logger.warning(f"question YT search failed: {e}")
        results = []
    members = []
    for v in results:
        if not v.get("video_id"):
            continue
        members.append(Candidate(
            title=v.get("title", ""), url=v.get("url", ""), source="YouTube",
            cluster=cluster, signal_score=0.0, video_id=v.get("video_id", ""),
            channel_title=v.get("channel_title", ""), view_count=v.get("view_count") or 0,
            thumbnail_url=v.get("thumbnail_url", ""), published_at=v.get("published_at", "")))
    return ScoredTopic(
        label=qtext, fingerprint=DedupCache.topic_fingerprint(qtext), cluster=cluster,
        score=0.0, signal_score=0.0, cluster_weight=0.0, members=members)


def _resolve_topic(item_id, cfg):
    """ScoredTopic for an idea id ('<n>'), question id ('q<fp>'), or backlog id ('b<uuid>')."""
    if item_id in _topic_cache:
        return _topic_cache[item_id]
    from .main import _topic_from_dict
    topic = None
    if item_id.startswith("q"):
        fp = item_id[1:]
        q = next((x for x in _questions_bank(cfg).active() if x.get("fingerprint") == fp), None)
        if q:
            topic = _question_topic(q.get("question", ""), q.get("cluster", ""), cfg)
    elif item_id.startswith("b"):
        from .backlog import BacklogStore
        bl = BacklogStore(cfg.data_dir)
        idea = bl.get(item_id[1:])
        if idea:
            # Search examples by the broad topic, but the video's IDENTITY is the chosen headline.
            topic = _question_topic(idea.topic, "", cfg)
            topic.label = idea.headline or idea.topic
    elif item_id.startswith("a"):
        from .archive_store import ArchiveStore
        arc = ArchiveStore(cfg.data_dir).get(item_id[1:])
        if arc and arc.topic:
            topic = _topic_from_dict(arc.topic)
        elif arc:
            topic = _question_topic(arc.label, arc.cluster, cfg)
    else:
        ideas = _get_ideas(cfg)
        try:
            n = int(item_id)
        except ValueError:
            return None
        if 1 <= n <= len(ideas):
            topic = _topic_from_dict(ideas[n - 1])
    if topic:
        _topic_cache[item_id] = topic
    return topic


def _backlog_ctx(item_id, cfg):
    """Full chosen-idea context for a backlog item ('b<uuid>'), else None.
    Feeds the thumbnail gap prompt so its recommendation ties to THIS idea + angle."""
    if not item_id.startswith("b"):
        return None
    from .backlog import BacklogStore
    idea = BacklogStore(cfg.data_dir).get(item_id[1:])
    if not idea:
        return None
    return {"headline": idea.headline or idea.topic, "topic": idea.topic,
            "angle": idea.angle, "format": idea.format, "description": idea.description}


# ── helpers ──────────────────────────────────────────────────────────────────

def _e(s):
    return html.escape(str(s or ""))


def _get_ideas(cfg):
    path = os.path.join(cfg.data_dir, "ideas.json")
    if not os.path.exists(path):
        return []
    return json.load(open(path, encoding="utf-8")).get("ideas", [])


def _time_ago(iso_str):
    if not iso_str:
        return ""
    import datetime as _dt
    try:
        dt = _dt.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        days = (_dt.datetime.now(_dt.timezone.utc) - dt).days
    except (ValueError, TypeError):
        return ""
    if days < 1:
        return "today"
    if days < 7:
        return "1 day ago" if days == 1 else f"{days} days ago"
    weeks = round(days / 7)
    if weeks < 5:
        return "1 week ago" if weeks == 1 else f"{weeks} weeks ago"
    months = round(days / 30)
    if months < 12:
        return "1 month ago" if months == 1 else f"{months} months ago"
    years = round(days / 365)
    return "1 year ago" if years == 1 else f"{years} years ago"


_YT_HOSTS = ("youtube.com", "youtu.be")


def _source_name_from_url(url):
    """Fallback source label derived from a URL's domain, for older entries mined before
    channel_title was captured (e.g. pre-2026-07-09 news items). Never used for YouTube
    links - a generic 'Youtube' label from the domain adds nothing over the video tag."""
    if not url:
        return ""
    from urllib.parse import urlparse
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return ""
    host = host[4:] if host.startswith("www.") else host
    if any(h in host for h in _YT_HOSTS):
        return ""
    label = host.split(".")[0] if host else ""
    return label.replace("-", " ").title()


def _byline(idea, top):
    """'Source · when' line: real publish date if we have one, else 'found' + capture date.
    Always names SOME source - falls back to the URL's domain, then the source-type
    label, so nothing renders unidentifiable (incl. entries mined before this existed)."""
    channel = (top.get("channel_title") or "").strip()
    if not channel:
        channel = _source_name_from_url(top.get("url", ""))
    if not channel:
        channel = SOURCE_LABEL.get((top.get("source") or "").lower(), "").title()
    published = top.get("published_at") or ""
    when = f"{_time_ago(published)}" if published else (
        f"found {_time_ago(idea.get('first_seen',''))}" if idea.get("first_seen") else "")
    if channel and when:
        return f"{channel} · {when}"
    return channel or when


def _why(idea):
    top = (idea.get("members") or [{}])[0]
    src = (top.get("source") or "").lower()
    if src == "youtube":
        ch = top.get("channel_title") or "the channel"
        return f"{top.get('outlier_ratio', 0)}x over {ch}'s usual views"
    if src in ("search", "autocomplete"):
        return "people are actively searching this on YouTube"
    if src == "news":
        return "trending in the news right now"
    if src == "comments":
        return "people keep asking this in the comments"
    return ""


def _md_to_html(text):
    if not text:
        return ""
    lines = text.split("\n")
    out, in_ul = [], False
    for raw in lines:
        line = raw.rstrip()
        if line.startswith("### "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<h4>{_inline(line[4:])}</h4>")
        elif line.startswith("## "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<h3>{_inline(line[3:])}</h3>")
        elif line.startswith("# "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<h2>{_inline(line[2:])}</h2>")
        elif line.startswith(("- ", "* ")):
            if not in_ul: out.append("<ul>"); in_ul = True
            out.append(f"<li>{_inline(line[2:])}</li>")
        elif line in ("---", "***"):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append("<hr>")
        elif line == "":
            if in_ul: out.append("</ul>"); in_ul = False
            out.append("")
        else:
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<p>{_inline(line)}</p>")
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


def _inline(text):
    escaped = _e(text)
    escaped = re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", escaped)
    return escaped


def _render_brief_html(p):
    titles_html = "".join(f"<li>{_e(t)}</li>" for t in (p.get("titles") or []))
    thumbs_html = "".join(f"<li>{_e(t)}</li>" for t in (p.get("thumbnail_concepts") or []))
    shorts_html = ""
    for s in (p.get("shorts_cuts") or []):
        shorts_html += (
            f"<div class='short-item'>"
            f"<div class='short-hook'>{_e(s.get('hook', ''))}</div>"
            f"<div class='short-meta'>Clip from: {_e(s.get('source_beat', ''))}</div>"
            f"<div class='short-meta'>{_e(s.get('why', ''))}</div>"
            f"</div>"
        )
    linkedin_html = "".join(
        f"<div class='li-post'>{_e(post)}</div>"
        for post in (p.get("linkedin_posts") or [])
    )

    def sec(title, body):
        if not body or body.strip() in ("", "<p></p>", "<ul></ul>"):
            return ""
        return f"<div class='sec'><div class='sec-label'>{_e(title)}</div><div class='sec-body'>{body}</div></div>"

    return (
        sec("Angle", f"<p><strong>{_e(p.get('chosen_angle',''))}</strong></p><p>{_e(p.get('angle_rationale',''))}</p>")
        + sec("Format", f"<p>{_e(p.get('chosen_format',''))}</p>")
        + sec("Build / show on screen", f"<p>{_e(p.get('chosen_build',''))}</p>")
        + sec("Script guide", _md_to_html(p.get("script_guide", "")))
        + sec("Title options", f"<ul>{titles_html}</ul>" if titles_html else "")
        + sec("Thumbnail concepts", f"<ul>{thumbs_html}</ul>" if thumbs_html else "")
        + sec("YouTube description", _md_to_html(p.get("description", "")))
        + sec("Shorts cut-points", shorts_html)
        + sec("LinkedIn posts", linkedin_html)
    )


# ── page generation ───────────────────────────────────────────────────────────

def _build_spa(ideas, questions=None, dismissed=None, unread=None):
    questions = questions or []
    dismissed = dismissed or set()
    unread = unread or set()
    by_cluster = {}
    for i, idea in enumerate(ideas, 1):
        if idea.get("fingerprint") in dismissed:
            continue
        by_cluster.setdefault(idea.get("cluster", "other"), {"ideas": [], "qs": []})["ideas"].append((i, idea))
    for q in questions:
        if q.get("fingerprint") in dismissed:
            continue
        by_cluster.setdefault(q.get("cluster", "other"), {"ideas": [], "qs": []})["qs"].append(q)

    clusters_html = ""
    for cluster, grp in by_cluster.items():
        color = CLUSTER_COLOR.get(cluster, "#7a8a99")
        cards = ""
        for n, idea in grp["ideas"]:
            top = (idea.get("members") or [{}])[0]
            src = (top.get("source") or "").lower()
            src_label = SOURCE_LABEL.get(src, src or "idea")
            why = _why(idea)
            title_escaped = _e(idea.get("label", ""))
            is_new = bool(idea.get("new"))
            is_done = bool(idea.get("done"))
            fp = _e(idea.get("fingerprint", ""))
            is_unread = idea.get("fingerprint") in unread
            source_url = _e(top.get("url", ""))
            first_seen = _e(idea.get("first_seen") or top.get("published_at") or "")
            score = idea.get("score", 0) or 0
            outlier = top.get("outlier_ratio", 0) or 0
            outlier_badge = f'<span class="tag-outlier" title="{outlier}x over baseline">🔥 {outlier}x</span>' if outlier > 0 else ''
            new_pill = '<span class="pill-new">New</span>' if is_new else ''
            unread_dot = '<span class="unread-dot" title="New since your last visit"></span>' if is_unread else ''
            source_link = f'<a class="source-link" href="{source_url}" target="_blank" title="View source">🔗</a>' if source_url else ''
            cards += (
                f'<div class="idea-card"'
                f' data-text="{title_escaped} {_e(why)}"'
                f' data-source="{_e(src_label)}"'
                f' data-fp="{fp}" data-first-seen="{first_seen}" data-score="{score}"'
                f' data-title="{title_escaped}" data-cluster="{_e(cluster)}" data-why="{_e(why)}"'
                f' data-url="{source_url}" data-outlier="{outlier}" data-src-label="{_e(src_label)}"'
                f' data-new="{"1" if is_new else "0"}" data-done="{"1" if is_done else "0"}">'
                f'{unread_dot}'
                f'<div class="idea-top">'
                f'<span class="rank">#{n}</span>'
                f'<span class="tag" style="background:{color}">{_e(src_label)}</span>'
                f'{outlier_badge}'
                f'{new_pill}'
                f'<span class="score">{score:.2f}</span>'
                f'{source_link}'
                f'</div>'
                f'<div class="idea-title">{title_escaped}</div>'
                + (f'<div class="idea-byline">{_e(_byline(idea, top))}</div>' if _byline(idea, top) else '')
                + f'<div class="idea-why">{_e(why)}</div>'
                f'<div class="idea-actions">'
                f'<button class="explore-btn"'
                f' data-id="{n}" data-title="{title_escaped}" data-cluster="{_e(cluster)}"'
                f' onclick="openWorkshop(this)">Explore</button>'
                f'<button class="save-btn" title="Save to archive" onclick="saveToArchive(this)">💾 Save</button>'
                f'<button class="dismiss-btn" title="Dismiss" onclick="dismissCard(this)">✕</button>'
                f'</div>'
                f'</div>'
            )
        for q in grp["qs"]:
            qfp = _e(q.get("fingerprint", ""))
            qtext = _e(q.get("question", ""))
            is_unread = q.get("fingerprint") in unread
            first_seen = _e(q.get("first_seen", ""))
            unread_dot = '<span class="unread-dot" title="New since your last visit"></span>' if is_unread else ''
            cards += (
                f'<div class="idea-card q-card" data-text="{qtext}" data-source="question"'
                f' data-fp="{qfp}" data-first-seen="{first_seen}" data-score="0"'
                f' data-title="{qtext}" data-cluster="{_e(cluster)}" data-why="" data-url=""'
                f' data-outlier="0" data-src-label="question" data-new="0" data-done="0">'
                f'{unread_dot}'
                f'<div class="idea-top">'
                f'<span class="tag tag-q">question</span>'
                f'<span class="q-del" title="Remove this question" onclick="rejectQuestion(this,\'{qfp}\')">&times;</span>'
                f'</div>'
                f'<div class="idea-title">{qtext}</div>'
                f'<div class="idea-actions">'
                f'<button class="explore-btn"'
                f' data-id="q{qfp}" data-title="{qtext}" data-cluster="{_e(cluster)}"'
                f' onclick="openWorkshop(this)">Explore</button>'
                f'<button class="save-btn" title="Save to archive" onclick="saveToArchive(this)">💾 Save</button>'
                f'<button class="dismiss-btn" title="Dismiss" onclick="dismissCard(this)">✕</button>'
                f'</div>'
                f'</div>'
            )
        count = len(grp["ideas"]) + len(grp["qs"])
        clusters_html += (
            f'<details class="cluster">'
            f'<summary class="cluster-hd">'
            f'<span class="dot" style="background:{color}"></span>'
            f'<span>{_e(cluster)}</span>'
            f'<em>{count}</em>'
            f'<span class="chev">›</span>'
            f'</summary>'
            f'<div class="cluster-grid">{cards}</div>'
            f'</details>'
        )

    import datetime
    ts = datetime.datetime.now().strftime("%d %b %Y, %H:%M")

    from .llm.prompts import format_palette, angle_palette
    return (_SPA_TEMPLATE
            .replace("{{TOTAL}}", str(len(ideas)))
            .replace("{{NQ}}", str(len(questions)))
            .replace("{{TS}}", ts)
            .replace("{{CLUSTERS}}", clusters_html or '<p style="color:#6a7785;padding:30px 0">No ideas yet. Run mine first.</p>')
            .replace("{{CLUSTER_COLORS}}", json.dumps(CLUSTER_COLOR))
            .replace("{{CLUSTERS_LIST}}", json.dumps(CLUSTERS))
            .replace("{{FORMAT_PALETTE}}", json.dumps(format_palette()))
            .replace("{{ANGLE_PALETTE}}", json.dumps(angle_palette())))


# ── app factory ───────────────────────────────────────────────────────────────

def create_app(cfg):
    from .llm.client import make_client
    from .utils.dedup import DedupCache
    from .main import _topic_from_dict

    llm = make_client(cfg)
    dedup = DedupCache(cfg.seen_file)
    from .image_gen import HiggsfieldClient
    imggen = HiggsfieldClient(cfg)

    app = Flask(__name__)
    app.before_request(_require_tool_password)

    from .feed_state import FeedStateStore
    feed_state = FeedStateStore(cfg.data_dir)

    @app.route("/")
    def index():
        ideas = _get_ideas(cfg)
        questions = _questions_bank(cfg).active()
        dismissed = feed_state.dismissed_set()
        previous_visit = feed_state.touch_last_visit()
        unread = set()
        if previous_visit:
            unread = {
                it.get("fingerprint") for it in (ideas + questions)
                if (it.get("first_seen") or "") > previous_visit
            }
        return _build_spa(ideas, questions, dismissed=dismissed, unread=unread)

    @app.route("/api/study/<item_id>")
    def api_study(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "not found"}), 404
        raw_types = request.args.get("types", "")
        types = [t.strip() for t in raw_types.split(",") if t.strip()] or None
        try:
            from .stages.study import run_study
            from .stages.ideate import run_ideate
            study = run_study(topic, cfg, llm)
            _study_cache[item_id] = study
            concepts = run_ideate(topic, study, cfg, llm, types=types)
            return jsonify({"concepts": concepts})
        except Exception as e:
            logger.error(f"Study/ideate failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/make", methods=["POST"])
    def api_make():
        data = request.json or {}
        item_id = str(data.get("id", data.get("n", "")))
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "not found"}), 404
        study = _study_cache.get(item_id)
        if not study:
            return jsonify({"error": "study not run yet"}), 400
        concept = data.get("concept")
        try:
            from .stages.research import run_deep_research
            from .stages.make import run_make
            research = run_deep_research(topic, study, concept, cfg, llm)
            _research_cache[item_id] = research
            package = run_make(topic, study, cfg, llm, chosen_concept=concept, research=research)
            _package_cache[item_id] = package
            return jsonify({"html": _render_brief_html(asdict(package))})
        except Exception as e:
            logger.error(f"Make failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/winners/<item_id>")
    def api_winners(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"winners": [], "pattern": "", "niche_convention": ""})
        if item_id in _winners_cache:
            return jsonify(_winners_cache[item_id])
        cands = _all_winners(_get_ideas(cfg))
        if not cands:
            return jsonify({"winners": [], "pattern": "", "niche_convention": ""})
        try:
            from .stages.thumbnail_research import analyze_winners
            res = analyze_winners(cands, topic.label, cfg, llm)
        except Exception as e:
            logger.error(f"Winners analysis failed for {item_id}: {e}")
            return jsonify({"winners": cands[:6], "pattern": "", "niche_convention": ""})
        payload = {"winners": res["curated"], "pattern": res.get("pattern", ""),
                   "niche_convention": res.get("niche_convention", "")}
        _winners_cache[item_id] = payload
        return jsonify(payload)

    @app.route("/api/thumbnails/<item_id>", methods=["POST"])
    def api_thumbnails(item_id):
        data = request.json or {}
        text = (data.get("text", "") or "").strip()
        if not text:
            package = _package_cache.get(item_id)
            if package and package.titles:
                text = package.titles[0]
        if not text:
            return jsonify({"error": "no headline text - write the brief first or type one in"}), 400
        try:
            from .thumbnails import generate_thumbnails
            bg_bytes = None
            warning = ""
            if data.get("ai") and imggen.enabled:
                prompt = (_winners_cache.get(item_id) or {}).get("image_prompt", "")
                if prompt:
                    url = imggen.generate(prompt)
                    bg_bytes = imggen.fetch_image(url) if url else None
                    if not bg_bytes:
                        warning = "AI background unavailable (credits/limit?) - showing branded drafts"
                else:
                    warning = "No image spec yet - open the brief so the winners analysis runs first"
            return jsonify({"images": generate_thumbnails(text, bg_bytes=bg_bytes),
                            "text": text, "ai_used": bool(bg_bytes), "warning": warning})
        except Exception as e:
            logger.error(f"Thumbnail generation failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    # ── thumbnail workshop routes ──────────────────────────────────────────────

    @app.route("/api/thumbnail-workshop/<item_id>/gap", methods=["POST"])
    def api_tw_gap(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "topic not found"}), 404
        study = _study_cache.get(item_id)
        idea_ctx = _backlog_ctx(item_id, cfg)
        try:
            from .stages.thumbnail_workshop import phase1_gap
            result = phase1_gap(topic, study, cfg, llm, idea_ctx)
            return jsonify(result)
        except Exception as e:
            logger.error(f"Workshop gap phase failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/thumbnail-workshop/<item_id>/design", methods=["POST"])
    def api_tw_design(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "topic not found"}), 404
        data = request.json or {}
        gap_type = data.get("gap_type", "")
        gap_question = data.get("gap_question", "")
        if not gap_type or not gap_question:
            return jsonify({"error": "gap_type and gap_question required"}), 400
        try:
            from .stages.thumbnail_workshop import phase2_design
            result = phase2_design(topic, gap_type, gap_question, cfg, llm, _backlog_ctx(item_id, cfg))
            return jsonify(result)
        except Exception as e:
            logger.error(f"Workshop design phase failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    # ── dev workspace (per-idea database: thumbnail notes/uploads, intro, outline) ──

    from .dev_store import DevWorkspaceStore
    dev_store = DevWorkspaceStore(cfg.data_dir)

    from .style_corpus import StyleCorpusStore
    style_corpus = StyleCorpusStore(cfg.data_dir)

    # Fields that mean the user has actually STARTED developing an idea (so the backlog
    # button reads "Resume", not "Develop"). Deliberately excludes thumbnail_suggestion,
    # which auto-generates on first open without any deliberate action from them.
    _DEV_STARTED_FIELDS = ("thumbnail_notes", "confirmed_gap_type", "confirmed_main_character",
                           "chosen_thumbnail_filename", "intro_input_hook", "intro_input_gap",
                           "intro_input_context", "intro_input_bias", "intro", "intro_visuals", "outline")

    def _dev_started(item_id):
        rec = dev_store.get(item_id)
        if any(str(rec.get(f, "") or "").strip() for f in _DEV_STARTED_FIELDS):
            return True
        d = os.path.join(cfg.data_dir, "thumbnail_uploads", item_id)  # uploaded thumbnails on disk
        return os.path.isdir(d) and any(os.listdir(d))

    _ITEM_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
    _THUMB_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    _THUMB_MAX_BYTES = 15 * 1024 * 1024  # 15MB per file

    def _thumb_dir(item_id):
        if not _ITEM_ID_RE.match(item_id):
            return None
        d = os.path.join(cfg.data_dir, "thumbnail_uploads", item_id)
        os.makedirs(d, exist_ok=True)
        return d

    def _thumb_list(item_id):
        d = _thumb_dir(item_id)
        if not d:
            return []
        files = sorted(os.listdir(d), key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
        return [{"filename": f, "url": f"/data/thumbnail-uploads/{item_id}/{f}"} for f in files]

    @app.route("/api/dev-workspace/<item_id>")
    def api_dev_workspace_get(item_id):
        record = dev_store.get(item_id)
        record["thumbnails"] = _thumb_list(item_id)
        return jsonify(record)

    @app.route("/api/dev-workspace/<item_id>/save", methods=["POST"])
    def api_dev_workspace_save(item_id):
        patch = request.json or {}
        allowed = {"thumbnail_notes", "intro", "shot_list", "intro_rationale", "outline", "outline_rationale", "cta",
                   "confirmed_gap_type", "confirmed_main_character", "chosen_thumbnail_filename", "thumbnail_suggestion",
                   "intro_input_hook", "intro_input_gap", "intro_input_context", "intro_input_bias",
                   "intro_locked", "intro_visuals", "intro_visuals_rationale", "intro_visuals_locked",
                   "script_ideas", "script_research_raw"}
        patch = {k: v for k, v in patch.items() if k in allowed}
        record = dev_store.update(item_id, patch)
        return jsonify(record)

    @app.route("/api/thumbnail-uploads/<item_id>", methods=["GET", "POST"])
    def api_thumb_uploads(item_id):
        d = _thumb_dir(item_id)
        if not d:
            return jsonify({"error": "invalid id"}), 400
        if request.method == "GET":
            return jsonify({"thumbnails": _thumb_list(item_id)})
        import uuid
        saved = []
        for f in request.files.getlist("files"):
            if not f or not f.filename:
                continue
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in _THUMB_EXTS:
                continue
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(0)
            if size > _THUMB_MAX_BYTES:
                continue
            name = f"{uuid.uuid4().hex[:12]}_{secure_filename(f.filename)}"
            f.save(os.path.join(d, name))
            saved.append(name)
        if not saved:
            return jsonify({"error": "no valid image files (png/jpg/jpeg/webp/gif, under 15MB each)"}), 400
        return jsonify({"thumbnails": _thumb_list(item_id)})

    @app.route("/api/thumbnail-uploads/<item_id>/delete", methods=["POST"])
    def api_thumb_delete(item_id):
        d = _thumb_dir(item_id)
        if not d:
            return jsonify({"error": "invalid id"}), 400
        filename = secure_filename((request.json or {}).get("filename", ""))
        path = os.path.join(d, filename)
        if filename and os.path.isfile(path):
            os.remove(path)
        return jsonify({"thumbnails": _thumb_list(item_id)})

    @app.route("/data/thumbnail-uploads/<item_id>/<filename>")
    def serve_thumb_upload(item_id, filename):
        d = _thumb_dir(item_id)
        if not d:
            return jsonify({"error": "invalid id"}), 400
        safe = secure_filename(filename)
        if not safe or not os.path.isfile(os.path.join(d, safe)):
            abort(404)
        return send_from_directory(d, safe)

    # ── script workshop (intro, then outline) ──────────────────────────────────

    @app.route("/api/script/<item_id>/intro", methods=["POST"])
    def api_script_intro(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "topic not found"}), 404
        data = request.json or {}
        inputs = data.get("inputs") or {}
        idea_ctx = _backlog_ctx(item_id, cfg)
        try:
            from .stages.script_workshop import generate_intro
            result = generate_intro(topic, cfg, llm, inputs, idea_ctx)
            dev_store.update(item_id, {
                "intro": result.get("intro_script", ""),
                # pristine AI draft, kept separate from `intro` (which the user then edits)
                # so the future learning corpus can capture the edit diff. Server-set only.
                "intro_ai_draft": result.get("intro_script", ""),
                "intro_rationale": result.get("rationale", ""),
                # persist the raw notes too, so reopening restores the boxes
                "intro_input_hook": (inputs.get("hook") or "").strip(),
                "intro_input_gap": (inputs.get("gap") or "").strip(),
                "intro_input_context": (inputs.get("context") or "").strip(),
                "intro_input_bias": (inputs.get("input_bias") or "").strip(),
            })
            return jsonify(result)
        except Exception as e:
            logger.error(f"Intro generation failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/script/<item_id>/log-intro", methods=["POST"])
    def api_script_log_intro(item_id):
        """Append this finalised intro to the style corpus (raw material for a future
        self-improving feature - NOTHING reads it yet). Silent + non-fatal: logging must
        never break the lock flow. Fired by the browser when the user locks the intro."""
        try:
            rec = dev_store.get(item_id)
            final_intro = (request.json or {}).get("final_intro") or rec.get("intro", "")
            ai_draft = rec.get("intro_ai_draft", "")
            idea_ctx = _backlog_ctx(item_id, cfg) or {}
            topic = _resolve_topic(item_id, cfg)
            style_corpus.append({
                "item_id": item_id,
                "topic": (topic.label if topic else "") or idea_ctx.get("topic", ""),
                "headline": idea_ctx.get("headline", ""),
                "inputs": {
                    "hook": rec.get("intro_input_hook", ""),
                    "gap": rec.get("intro_input_gap", ""),
                    "context": rec.get("intro_input_context", ""),
                    "input_bias": rec.get("intro_input_bias", ""),
                },
                "ai_draft": ai_draft,
                "final_intro": final_intro,
                "edited": bool(final_intro.strip()) and final_intro.strip() != ai_draft.strip(),
            })
            return jsonify({"ok": True, "corpus_size": style_corpus.count()})
        except Exception as e:
            logger.warning(f"Style corpus logging failed for {item_id}: {e}")
            return jsonify({"ok": False}), 200

    @app.route("/api/script/<item_id>/visuals", methods=["POST"])
    def api_script_visuals(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "topic not found"}), 404
        data = request.json or {}
        intro_script = (data.get("intro_script", "") or "").strip()
        if not intro_script:
            intro_script = dev_store.get(item_id).get("intro", "")
        if not intro_script:
            return jsonify({"error": "no intro yet - write and lock the intro first"}), 400
        idea_ctx = _backlog_ctx(item_id, cfg)
        thumbnail_ctx = data.get("thumbnail_ctx") or None
        try:
            from .stages.script_workshop import generate_intro_visuals
            result = generate_intro_visuals(topic, intro_script, cfg, llm, idea_ctx, thumbnail_ctx)
            dev_store.update(item_id, {
                "intro_visuals": result.get("visuals", ""),
                "intro_visuals_rationale": result.get("rationale", ""),
            })
            return jsonify(result)
        except Exception as e:
            logger.error(f"Intro visuals generation failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/script/<item_id>/organize-research", methods=["POST"])
    def api_script_organize_research(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "topic not found"}), 404
        data = request.json or {}
        research = (data.get("research", "") or "").strip()
        if not research:
            return jsonify({"error": "paste your research first"}), 400
        try:
            from .stages.script_workshop import generate_organize_research
            result = generate_organize_research(topic, research, cfg, llm)
            dev_store.update(item_id, {
                "script_research_raw": research,
                "script_ideas": result.get("organized", ""),
            })
            return jsonify(result)
        except Exception as e:
            logger.error(f"Organize-research failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/script/<item_id>/write-script", methods=["POST"])
    def api_script_write(item_id):
        topic = _resolve_topic(item_id, cfg)
        if not topic:
            return jsonify({"error": "topic not found"}), 404
        data = request.json or {}
        intro_script = (data.get("intro_script", "") or "").strip()
        if not intro_script:
            intro_script = dev_store.get(item_id).get("intro", "")
        if not intro_script:
            return jsonify({"error": "no confirmed intro yet - generate the intro first"}), 400
        ideas = (data.get("ideas", "") or "").strip()
        if not ideas:
            return jsonify({"error": "add your research/ideas above first"}), 400
        try:
            from .stages.script_workshop import generate_script_from_ideas
            result = generate_script_from_ideas(topic, intro_script, ideas, cfg, llm)
            dev_store.update(item_id, {
                "outline": result.get("outline", ""),
                "outline_rationale": result.get("rationale", ""),
            })
            return jsonify(result)
        except Exception as e:
            logger.error(f"Script-from-ideas generation failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/deliver/<item_id>", methods=["POST"])
    def api_deliver(item_id):
        package = _package_cache.get(item_id)
        if not package:
            return jsonify({"error": "no package — write the brief first"}), 400
        topic = _resolve_topic(item_id, cfg)
        study = _study_cache.get(item_id)
        try:
            from .stages.deliver import run_deliver
            page_id = run_deliver(package, topic, study, cfg, dedup)
            dedup.save()
            return jsonify({"ok": bool(page_id), "error": "" if page_id else "Notion write failed — check logs"})
        except Exception as e:
            logger.error(f"Deliver failed for {item_id}: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/questions/add", methods=["POST"])
    def api_q_add():
        data = request.json or {}
        text = (data.get("text", "") or "").strip()
        cluster = (data.get("cluster", "") or "").strip() or "content"
        if not text:
            return jsonify({"error": "empty"}), 400
        bank = _questions_bank(cfg)
        ok = bank.add(text, cluster=cluster, source="manual")
        bank.save()
        from .questions import fingerprint
        return jsonify({"ok": ok, "duplicate": not ok, "fp": fingerprint(text), "cluster": cluster})

    @app.route("/api/questions/reject", methods=["POST"])
    def api_q_reject():
        fp = (request.json or {}).get("fp", "")
        if not fp:
            return jsonify({"error": "no fp"}), 400
        bank = _questions_bank(cfg)
        bank.reject(fp)
        bank.save()
        _topic_cache.pop("q" + fp, None)
        return jsonify({"ok": True})

    # ── backlog (ideas to develop) ─────────────────────────────────────────────

    from .backlog import BacklogStore, BacklogIdea
    backlog = BacklogStore(cfg.data_dir)

    from .research_store import ResearchStore
    research_store = ResearchStore(cfg.data_dir)

    @app.route("/api/backlog/list")
    def api_backlog_list():
        ideas = backlog.list_all()
        out = []
        for i in ideas:
            d = i.to_dict()
            d["started"] = _dev_started("b" + i.id)
            out.append(d)
        return jsonify({"ideas": out})

    @app.route("/api/backlog/add", methods=["POST"])
    def api_backlog_add():
        data = request.json or {}
        topic = (data.get("topic", "") or "").strip()
        format_type = (data.get("format", "") or "").strip()
        angle = (data.get("angle", "") or "").strip()
        headline = (data.get("headline", "") or "").strip()
        description = (data.get("description", "") or "").strip()
        view_goal = data.get("view_goal", 0)
        source_id = data.get("source_id")
        if not all([topic, format_type, angle, view_goal]):
            return jsonify({"error": "missing required fields"}), 400
        import uuid
        from datetime import datetime
        idea = BacklogIdea(
            id=str(uuid.uuid4()),
            topic=topic,
            format=format_type,
            angle=angle,
            view_goal=int(view_goal),
            verified_at=datetime.now().isoformat(),
            headline=headline,
            description=description,
            source_id=source_id
        )
        backlog.add(idea)
        return jsonify(idea.to_dict())

    @app.route("/api/backlog/remove/<idea_id>", methods=["POST"])
    def api_backlog_remove(idea_id):
        ok = backlog.remove(idea_id)
        return jsonify({"ok": ok})

    @app.route("/api/backlog/mark-notion/<idea_id>", methods=["POST"])
    def api_backlog_mark_notion(idea_id):
        data = request.json or {}
        page_id = data.get("page_id", "")
        ok = backlog.mark_sent_to_notion(idea_id, page_id)
        return jsonify({"ok": ok})

    # ── topic research phase ──────────────────────────────────────────────────────

    @app.route("/api/topic-research", methods=["POST"])
    def api_topic_research():
        data = request.json or {}
        topic = (data.get("topic", "") or "").strip()
        view_goal = data.get("view_goal", 1000)
        if not topic:
            return jsonify({"error": "topic required"}), 400
        try:
            from .stages.topic_research import run_topic_research
            result = run_topic_research(topic, int(view_goal), cfg)
            return jsonify(result)
        except Exception as e:
            logger.error(f"Topic research failed for '{topic}': {e}")
            return jsonify({"error": str(e)}), 500

    # ── base ideas generator ────────────────────────────────────────────────────

    @app.route("/api/base-ideas", methods=["POST"])
    def api_base_ideas():
        data = request.json or {}
        topic = (data.get("topic", "") or "").strip()
        competitor_videos = data.get("competitor_videos", [])
        formats = data.get("formats") or None
        angles = data.get("angles") or None
        if not topic:
            return jsonify({"error": "topic required"}), 400
        try:
            from .stages.base_ideas import run_generate_base_ideas
            ideas = run_generate_base_ideas(topic, competitor_videos, cfg, llm, formats, angles)
            return jsonify({"ideas": ideas})
        except Exception as e:
            logger.error(f"Base ideas generation failed for '{topic}': {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/base-ideas/regenerate", methods=["POST"])
    def api_base_ideas_regenerate():
        data = request.json or {}
        topic = (data.get("topic", "") or "").strip()
        competitor_videos = data.get("competitor_videos", [])
        locked_ideas = data.get("locked_ideas", [])
        formats = data.get("formats") or None
        angles = data.get("angles") or None
        if not topic:
            return jsonify({"error": "topic required"}), 400
        try:
            from .stages.base_ideas import run_regenerate_slots
            ideas = run_regenerate_slots(topic, competitor_videos, locked_ideas, cfg, llm, formats, angles)
            return jsonify({"ideas": ideas})
        except Exception as e:
            logger.error(f"Base ideas regenerate failed: {e}")
            return jsonify({"error": str(e)}), 500

    # ── persistent research sessions ──────────────────────────────────────────────

    @app.route("/api/research-sessions")
    def api_research_sessions():
        return jsonify({"sessions": research_store.all()})

    @app.route("/api/research-session", methods=["POST"])
    def api_research_session_save():
        data = request.json or {}
        source_id = (data.get("source_id", "") or "").strip()
        if not source_id:
            return jsonify({"error": "source_id required"}), 400
        record = research_store.save(source_id, data)
        return jsonify({"ok": True, "updated_at": record["updated_at"]})

    @app.route("/api/research-session/remove/<source_id>", methods=["POST"])
    def api_research_session_remove(source_id):
        return jsonify({"ok": research_store.remove(source_id)})

    # ── archive (save/dismiss - the daily-scroll reading list) ─────────────────

    from .archive_store import ArchiveStore, ArchivedItem
    archive = ArchiveStore(cfg.data_dir)

    def _idea_topic_dict(fp):
        """Full topic dict for fp if it's a live idea (so an archived VIDEO stays
        explorable via a snapshot, even after ideas.json rotates it out later)."""
        for idea in _get_ideas(cfg):
            if idea.get("fingerprint") == fp:
                return idea
        return None

    @app.route("/api/archive/list")
    def api_archive_list():
        return jsonify({"items": [i.to_dict() for i in archive.list_all()]})

    @app.route("/api/archive/add", methods=["POST"])
    def api_archive_add():
        data = request.json or {}
        fp = (data.get("id", "") or "").strip()
        if not fp:
            return jsonify({"error": "id required"}), 400
        item = ArchivedItem(
            id=fp,
            label=(data.get("label", "") or "").strip(),
            cluster=(data.get("cluster", "") or "").strip(),
            why=(data.get("why", "") or "").strip(),
            source_label=(data.get("source_label", "") or "").strip(),
            url=(data.get("url", "") or "").strip(),
            outlier_ratio=float(data.get("outlier_ratio", 0) or 0),
            topic=_idea_topic_dict(fp),
        )
        archive.add(item)
        return jsonify({"ok": True})

    @app.route("/api/archive/remove/<item_id>", methods=["POST"])
    def api_archive_remove(item_id):
        return jsonify({"ok": archive.remove(item_id)})

    # ── feed state (dismiss = "delete the rest", reversible via undo) ──────────

    @app.route("/api/feed/dismiss", methods=["POST"])
    def api_feed_dismiss():
        fp = (request.json or {}).get("fp", "")
        if not fp:
            return jsonify({"error": "fp required"}), 400
        feed_state.dismiss(fp)
        return jsonify({"ok": True})

    @app.route("/api/feed/undismiss", methods=["POST"])
    def api_feed_undismiss():
        fp = (request.json or {}).get("fp", "")
        if not fp:
            return jsonify({"error": "fp required"}), 400
        feed_state.undismiss(fp)
        return jsonify({"ok": True})

    # ── Sources tab (every keyword/channel/feed - add/rename/REMOVE, for real) ──
    # Design decision: a toggle implies "still there"; removal should mean gone, so this
    # reads/writes config/sources.yaml directly rather than a soft-disable overlay.

    from urllib.parse import quote

    def _source_link(kind, s):
        if kind == "channel":
            return f"https://www.youtube.com/channel/{s.get('channel_id','')}"
        if kind == "keyword":
            return f"https://www.youtube.com/results?search_query={quote(s.get('query',''))}"
        if kind == "manual":
            return s.get("url", "")
        return s.get("feed_url", "")

    _SOURCE_STORE_KIND = {"news": "news", "manual": "manual"}  # else -> "youtube"

    @app.route("/api/sources/list")
    def api_sources_list():
        items = []
        for s in cfg.seeds.get("youtube", []) or []:
            if s.get("type") == "keyword":
                q = s.get("query", "")
                items.append({"kind": "keyword", "id": q, "label": s.get("note") or q,
                              "cluster": s.get("cluster", ""), "link": _source_link("keyword", s)})
            elif s.get("type") == "channel":
                cid = s.get("channel_id", "")
                items.append({"kind": "channel", "id": cid, "label": s.get("note", "") or cid,
                              "cluster": s.get("cluster", ""), "link": _source_link("channel", s)})
        for f in cfg.seeds.get("news", []) or []:
            url = f.get("feed_url", "")
            items.append({"kind": "news", "id": url, "label": f.get("note", "") or url,
                          "cluster": f.get("cluster", ""), "link": _source_link("news", f)})
        for m in cfg.seeds.get("manual", []) or []:
            url = m.get("url", "")
            items.append({"kind": "manual", "id": url, "label": m.get("note", "") or url,
                          "cluster": m.get("cluster", ""), "link": _source_link("manual", m)})
        return jsonify({"items": items})

    @app.route("/api/sources/remove", methods=["POST"])
    def api_sources_remove():
        data = request.json or {}
        kind, sid = data.get("kind", ""), data.get("id", "")
        if kind not in ("keyword", "channel", "news", "manual") or not sid:
            return jsonify({"error": "kind and id required"}), 400
        cfg.remove_source(_SOURCE_STORE_KIND.get(kind, "youtube"), sid)
        return jsonify({"ok": True})

    @app.route("/api/sources/rename", methods=["POST"])
    def api_sources_rename():
        data = request.json or {}
        kind, sid, label = data.get("kind", ""), data.get("id", ""), (data.get("label", "") or "").strip()
        if kind not in ("keyword", "channel", "news", "manual") or not sid or not label:
            return jsonify({"error": "kind, id and label required"}), 400
        cfg.rename_source(_SOURCE_STORE_KIND.get(kind, "youtube"), sid, label)
        return jsonify({"ok": True})

    # ── paste-a-link add-source box ─────────────────────────────────────────────

    @app.route("/api/sources/add", methods=["POST"])
    def api_sources_add():
        data = request.json or {}
        url = (data.get("url", "") or "").strip()
        cluster = (data.get("cluster", "") or "").strip()
        custom_label = (data.get("label", "") or "").strip()
        if not url:
            return jsonify({"error": "url required"}), 400
        if cluster not in CLUSTERS:
            return jsonify({"error": "a valid cluster is required"}), 400
        from .sources.resolve import is_youtube_url, resolve_source
        result = resolve_source(url)
        if "error" in result:
            # No RSS/Atom feed found (page itself was reachable) - track it as a manual,
            # read-yourself source instead of just failing. A real fetch failure (bad URL,
            # site down) or a broken YouTube link still hard-errors.
            if not is_youtube_url(url) and result["error"].startswith("No RSS/Atom feed found"):
                label = custom_label or url
                entry = {"url": url, "cluster": cluster, "note": label}
                cfg.add_source("manual", entry)
                return jsonify({"ok": True, "kind": "manual", "title": label})
            return jsonify({"error": result["error"]}), 400
        label = custom_label or result.get("title", "")
        if result["kind"] == "channel":
            entry = {"type": "channel", "channel_id": result["channel_id"], "cluster": cluster, "note": label}
            cfg.add_source("youtube", entry)
            return jsonify({"ok": True, "kind": "channel", "title": label})
        entry = {"feed_url": result["feed_url"], "cluster": cluster, "note": label}
        cfg.add_source("news", entry)
        return jsonify({"ok": True, "kind": "news", "title": label})

    # ── real RSS output (the personal reading feed - see src/feed_out.py) ────────

    @app.route("/feed.xml")
    def feed_xml():
        from .feed_out import build_feed_xml
        force = request.args.get("refresh") == "1"
        xml = build_feed_xml(cfg, force=force)
        return Response(xml, mimetype="application/rss+xml; charset=utf-8")

    @app.route("/learn")
    def learn_page():
        from .feed_out import build_feed_html
        force = request.args.get("refresh") == "1"
        html_out = build_feed_html(cfg, force=force)
        return Response(html_out, content_type="text/html; charset=utf-8")

    @app.route("/api/learn/favorite", methods=["POST"])
    def learn_favorite():
        from .feed_out import toggle_favorite
        data = request.json or {}
        link = (data.get("link") or "").strip()
        if not link:
            return jsonify({"error": "link required"}), 400
        saved = toggle_favorite(cfg, link, item=data)
        return jsonify({"ok": True, "saved": saved})

    @app.route("/api/learn/flag-source", methods=["POST"])
    def learn_flag_source():
        from .feed_out import flag_source
        data = request.json or {}
        source = (data.get("source") or "").strip()
        if not source:
            return jsonify({"error": "source required"}), 400
        count = flag_source(cfg, source, data.get("cluster", ""))
        return jsonify({"ok": True, "count": count})

    return app


def start(cfg):
    app = create_app(cfg)

    # No longer auto-opens a browser tab on startup (2026-08-31 -
    # it is now run mainly for the /feed.xml RSS output, not the
    # dashboard, and a tab popping open on every restart got old fast). Visit
    # http://localhost:5001/ yourself if you want the dashboard.
    print(f"\nContent engine running at  http://localhost:{PORT}/")
    print("Press Ctrl+C to stop.\n")
    app.run(port=PORT, debug=False, use_reloader=False, threaded=True)


# ── SPA template ──────────────────────────────────────────────────────────────

_SPA_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Content Engine</title>
<style>
:root{--ocean:#001026;--jungle:#113a1e;--line:#e4e8ec;--muted:#6a7785;--bg:#f6f8fa;--card:#fff}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#16202a;background:var(--bg);line-height:1.5;display:flex;flex-direction:column;min-height:100vh}
header{background:var(--ocean);color:#fff;padding:16px 22px;flex-shrink:0}
.hd-inner{display:flex;align-items:baseline;gap:14px}
.eyebrow{font-size:10px;letter-spacing:2px;text-transform:uppercase;color:#7fa8c9;font-weight:600}
.hd-title{font-size:18px;font-weight:700}
.hd-sub{font-size:12px;color:#9fb4c7;margin-left:auto}
/* tab bar */
#tab-bar{background:var(--card);border-bottom:1px solid var(--line);padding:0 22px;display:flex;gap:2px;flex-shrink:0;overflow-x:auto}
.tab-btn{padding:10px 16px;font-size:12.5px;font-weight:600;color:var(--muted);background:transparent;border:none;border-bottom:2px solid transparent;cursor:pointer;white-space:nowrap;transition:.1s;display:flex;align-items:center;gap:6px}
.tab-btn:hover{color:#16202a}
.tab-btn.active{color:var(--jungle);border-bottom-color:var(--jungle)}
.tab-close{font-size:14px;line-height:1;opacity:.5;padding:0 2px}
.tab-close:hover{opacity:1}
/* content */
#content{flex:1;overflow-y:auto}
.tab-panel{display:none;padding:22px 22px 60px;max-width:1040px;margin:0 auto}
.tab-panel.active{display:block}
/* formats & angles key */
.key-intro{font-size:13px;color:var(--muted);margin:6px 0 8px;max-width:780px;line-height:1.55}
.key-h{font-size:15px;margin:24px 0 2px;display:flex;align-items:center;gap:8px}
.key-count{font-size:11px;font-weight:600;color:var(--muted);background:#eef1f4;border-radius:10px;padding:1px 8px}
.key-sub{font-size:12.5px;color:var(--muted);margin-bottom:12px;max-width:780px}
.key-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.key-item{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--card)}
.key-item-h{display:flex;align-items:center;gap:8px;margin-bottom:3px}
.key-label{font-weight:700;font-size:13px;text-transform:capitalize}
.key-desc{font-size:12.5px;color:#4a5662;line-height:1.45}
.key-badge{font-size:10px;font-weight:600;padding:1px 7px;border-radius:10px;white-space:nowrap}
.key-on{background:#d4edda;color:#155724}
.key-off{background:#f1e0d0;color:#7a4a1e}
.key-ex{font-size:12px;color:var(--jungle);margin-top:5px;font-style:italic}
/* search */
.search-bar{margin-bottom:18px;display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.search-bar input[type=search]{flex:1;min-width:220px;padding:9px 14px;border:1.5px solid var(--line);border-radius:9px;font-size:13.5px;outline:none}
.search-bar input[type=search]:focus{border-color:var(--jungle)}
.chk{display:flex;align-items:center;gap:6px;font-size:12.5px;color:#55636f;cursor:pointer;user-select:none;white-space:nowrap}
.chk input{accent-color:var(--jungle);cursor:pointer}
.pill-new{background:var(--jungle);color:#fff;font-size:9px;font-weight:800;padding:2px 7px;border-radius:20px;text-transform:uppercase;letter-spacing:.5px}
/* question cards */
.q-card{border-style:dashed;border-color:#c9b6d6;background:#fcfaff}
.tag-q{background:#5f3f8a !important}
.q-del{margin-left:auto;color:#b0a0bf;font-size:18px;line-height:1;cursor:pointer;padding:0 2px;font-weight:700}
.q-del:hover{color:#8a3030}
/* add a question */
.addq-bar{display:flex;gap:9px;margin:-6px 0 14px;flex-wrap:wrap}
.addq-input{flex:1;min-width:260px;padding:9px 13px;border:1.5px solid var(--line);border-radius:8px;font-size:13px;outline:none}
.addq-input:focus{border-color:var(--jungle)}
.addq-cluster{padding:9px 10px;border:1.5px solid var(--line);border-radius:8px;font-size:12.5px;background:#fff}
.add-toggles{display:flex;gap:8px;margin-left:auto}
.btn-toggle-add{padding:6px 12px;border:1.5px dashed var(--line);border-radius:8px;background:transparent;font-size:12px;font-weight:700;color:#55636f;cursor:pointer;transition:.12s}
.btn-toggle-add:hover{border-color:var(--jungle);color:var(--jungle)}
/* concept type bar */
.type-bar{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin:-6px 0 18px;padding:10px 14px;background:var(--card);border:1px solid var(--line);border-radius:9px}
.type-bar-lbl{font-size:12px;font-weight:700;color:#3a4750}
.write-note{font-size:12px;color:var(--muted)}
/* clusters */
.cluster{margin-bottom:6px}
.cluster-hd{list-style:none;display:flex;align-items:center;gap:8px;cursor:pointer;padding:9px 14px;background:var(--card);border:1px solid var(--line);border-radius:9px;font-size:13px;font-weight:700;user-select:none}
.cluster-hd::-webkit-details-marker{display:none}
.cluster-hd .dot{width:8px;height:8px;border-radius:50%;flex-shrink:0}
.cluster-hd em{color:var(--muted);font-style:normal;font-size:11px;background:#eef1f4;padding:1px 8px;border-radius:10px}
.cluster-hd .chev{margin-left:auto;color:var(--muted);transition:.15s}
details[open] .chev{transform:rotate(90deg)}
.cluster-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;padding:10px 0 4px}
/* idea cards */
.idea-card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:13px}
.idea-top{display:flex;align-items:center;gap:7px;margin-bottom:7px}
.rank{font-size:12px;font-weight:800;color:var(--muted);min-width:26px}
.tag{color:#fff;font-size:10px;font-weight:700;padding:2px 8px;border-radius:20px;text-transform:capitalize}
.score{font-size:11px;font-weight:700;color:var(--muted);background:#eef1f4;padding:2px 7px;border-radius:8px;margin-left:auto;white-space:nowrap}
.idea-title{font-weight:700;font-size:13.5px;line-height:1.35;margin-bottom:4px}
.idea-byline{font-size:11px;color:var(--muted);margin-bottom:4px;font-weight:600}
.idea-why{font-size:12px;color:#55636f;margin-bottom:10px}
.source-link{text-decoration:none;font-size:12px;opacity:.6;margin-left:auto;transition:.12s}
.source-link:hover{opacity:1}
.explore-btn{width:100%;padding:7px;background:var(--jungle);color:#fff;border:none;border-radius:7px;font-size:12px;font-weight:700;cursor:pointer;transition:.12s}
.explore-btn:hover{background:#1a5530}
.explore-btn.explore-resume{background:#0b6e3a;box-shadow:inset 0 0 0 1px #2bb673}
.explore-btn.explore-resume:hover{background:#0d7d42}
/* idea card actions row (explore / save / dismiss) */
.idea-actions{display:flex;gap:6px;margin-top:2px}
.idea-actions .explore-btn{width:auto;flex:1}
.save-btn,.dismiss-btn{padding:7px 9px;background:#fff;border:1.5px solid var(--line);border-radius:7px;font-size:12px;font-weight:700;cursor:pointer;color:#3a4750;transition:.12s;white-space:nowrap}
.save-btn:hover{border-color:var(--jungle);color:var(--jungle)}
.save-btn.saved{background:#f0f8f3;border-color:var(--jungle);color:var(--jungle)}
.dismiss-btn{color:#9aa5ac;flex:0 0 auto}
.dismiss-btn:hover{border-color:#c0392b;color:#c0392b}
/* outlier badge */
.tag-outlier{background:#fff4e5;color:#8a5a00;font-size:10px;font-weight:800;padding:2px 7px;border-radius:20px;white-space:nowrap}
/* unread indicator */
.idea-card{position:relative}
.unread-dot{position:absolute;top:10px;right:10px;width:8px;height:8px;border-radius:50%;background:#2b7de1}
/* lens toggle */
.lens-bar{display:flex;align-items:center;gap:10px;margin-bottom:14px}
.lens-lbl{font-size:12px;font-weight:700;color:#3a4750}
.lens-btn{padding:9px 16px;border:1.5px solid var(--line);border-radius:9px;background:#fff;font-size:13px;font-weight:700;cursor:pointer;color:#55636f;transition:.12s}
.lens-btn em{font-style:normal;font-weight:500;font-size:11px;color:var(--muted);margin-left:6px}
.lens-btn.active{background:var(--jungle);color:#fff;border-color:var(--jungle)}
.lens-btn.active em{color:#cfe6da}
/* paste-a-link add-source box */
.addsrc-bar{display:flex;gap:9px;margin:0 0 6px;flex-wrap:wrap}
.addsrc-input{flex:1;min-width:300px;padding:9px 13px;border:1.5px solid var(--line);border-radius:8px;font-size:13px;outline:none}
.addsrc-input:focus{border-color:var(--jungle)}
.addsrc-msg{font-size:12px;margin:-2px 0 14px;min-height:16px}
.addsrc-msg.ok{color:var(--jungle)}
.addsrc-msg.err{color:#c0392b}
/* undo toast */
.undo-toast{position:fixed;bottom:20px;left:20px;background:#16202a;color:#fff;padding:11px 16px;border-radius:9px;font-size:12.5px;display:none;align-items:center;gap:12px;box-shadow:0 4px 14px rgba(0,0,0,.2);z-index:50}
.undo-toast.show{display:flex}
.undo-toast a{color:#7ec9a3;font-weight:700;cursor:pointer;text-decoration:underline}
/* sources tab */
.source-rows{display:flex;flex-direction:column;gap:6px;padding:10px 0 4px}
.source-row{display:flex;align-items:center;gap:10px;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:9px 12px;transition:.12s}
.src-kind{font-size:10px;font-weight:700;color:var(--muted);background:#eef1f4;padding:2px 8px;border-radius:20px;text-transform:uppercase;letter-spacing:.3px;white-space:nowrap}
.src-label{font-size:13px;flex:1;word-break:break-word;cursor:pointer}
.src-label:hover{text-decoration:underline;text-decoration-style:dotted}
.src-remove{padding:6px 12px;background:#fff;border:1.5px solid var(--line);border-radius:7px;font-size:11.5px;font-weight:700;color:#9aa5ac;cursor:pointer;transition:.12s;flex-shrink:0}
.src-remove:hover{border-color:#c0392b;color:#c0392b}
/* topic research */
.tr-form{display:flex;flex-direction:column;gap:10px;max-width:560px}
.tr-lbl{font-size:12px;font-weight:700;color:#3a4750;margin-bottom:-4px}
.tr-inp{padding:9px 13px;border:1.5px solid var(--line);border-radius:8px;font-size:13.5px;outline:none;width:100%}
.tr-inp:focus{border-color:var(--jungle)}
.tr-stats{display:flex;gap:16px;margin-bottom:18px;flex-wrap:wrap}
.tr-stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 20px;text-align:center;min-width:110px;cursor:pointer;transition:border-color .15s,box-shadow .15s}
.tr-stat:hover{border-color:#aab8c2;box-shadow:0 2px 6px rgba(0,0,0,.07)}
.tr-stat-good{border-color:var(--jungle);background:#f0f8f3}
.tr-stat-active{border-color:var(--jungle)!important;background:#e6f4ec!important;box-shadow:0 0 0 3px rgba(17,58,30,.12)!important}
.tr-stat-n{display:block;font-size:24px;font-weight:800;color:#001026}
.tr-stat-l{font-size:11px;color:#6a7785;margin-top:2px}
.tr-section-lbl{font-size:12px;font-weight:700;color:#3a4750;margin-bottom:8px}
.tr-video-list{display:flex;flex-direction:column;gap:6px;margin-bottom:16px;max-height:420px;overflow-y:auto}
.tr-video-item{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 13px;display:flex;gap:12px;align-items:center}
.tr-video-thumb{flex-shrink:0;width:140px;height:79px;border-radius:5px;object-fit:cover;background:#e8ecef}
.tr-video-body{flex:1;min-width:0}
.tr-video-title{font-size:13px;font-weight:600;color:var(--jungle);text-decoration:none;display:block;margin-bottom:3px}
.tr-video-title:hover{text-decoration:underline}
.tr-video-meta{font-size:11px;color:#6a7785;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.tr-badge{font-size:9px;font-weight:800;padding:1px 6px;border-radius:8px;text-transform:uppercase}
.tr-outlier{background:#d4edda;color:#155724}
.tr-goal{background:#cce5ff;color:#004085}
.tr-ratio{background:#f0f0f0;color:#55636f}
.tr-signal{padding:12px 16px;border-radius:8px;font-size:13px;font-weight:600;margin-bottom:16px}
.tr-signal-go{background:#d4edda;color:#155724}
.tr-signal-warn{background:#fff3cd;color:#856404}
/* base ideas grid */
.bi-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;margin-bottom:16px}
.bi-slot{background:var(--card);border:1.5px solid var(--line);border-radius:10px;padding:13px;display:flex;flex-direction:column;gap:8px;transition:.12s}
.bi-locked{border-color:var(--jungle);background:#f0f8f3}
.bi-slot-top{display:flex;align-items:center;justify-content:space-between}
.bi-slot-num{font-size:11px;font-weight:800;color:var(--muted)}
.bi-lock-btn{font-size:11px;padding:3px 9px;border:1px solid var(--line);background:#fff;border-radius:6px;cursor:pointer;transition:.12s;white-space:nowrap}
.bi-lock-btn:hover{background:#f0f8f3;border-color:var(--jungle)}
.bi-format-row{display:flex;align-items:center;gap:8px}
.bi-format-sel{padding:5px 8px;border:1px solid var(--line);border-radius:6px;font-size:12px;background:#fff}
.bi-slot-badge{font-size:11px;font-weight:700;background:#113a1e;color:#fff;padding:2px 8px;border-radius:8px;text-transform:capitalize}
.bi-angle-inp{width:100%;padding:6px 10px;border:1px solid var(--line);border-radius:7px;font-size:12.5px;outline:none}
.bi-angle-inp:focus{border-color:var(--jungle)}
.bi-headline{font-size:15px;font-weight:700;line-height:1.32;color:#16202a;margin:2px 0 2px;cursor:pointer}
.bi-headline:hover{text-decoration:underline;text-decoration-style:dotted;text-decoration-color:var(--muted)}
.bi-edit-hint{font-size:10px;color:var(--muted);margin:-4px 0 0}
.bi-meta-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.bi-angle-view{font-size:11px;font-weight:600;color:#55636f;background:#f0f3f6;padding:2px 8px;border-radius:8px}
.bi-headline-edit{width:100%;padding:6px 8px;border:1.5px solid var(--jungle);border-radius:7px;font-size:14px;font-weight:700;font-family:inherit;resize:vertical;box-sizing:border-box}
.bi-chip-row{display:flex;flex-wrap:wrap;gap:5px;margin-top:2px}
.bi-chip{font-size:11px;padding:3px 9px;border:1px solid var(--line);border-radius:12px;background:#fff;cursor:pointer;transition:.12s}
.bi-chip:hover{border-color:var(--jungle)}
.bi-chip.on{background:#113a1e;border-color:#113a1e;color:#fff}
.bi-edit-actions{display:flex;gap:8px;margin-top:2px}
.bi-edit-save{font-size:11px;font-weight:700;padding:4px 12px;border-radius:6px;border:1px solid var(--jungle);background:var(--jungle);color:#fff;cursor:pointer}
.bi-edit-cancel{font-size:11px;padding:4px 12px;border-radius:6px;border:1px solid var(--line);background:#fff;cursor:pointer}
.bi-desc{font-size:11.5px;color:#55636f;line-height:1.5}
.bi-actions{display:flex;gap:10px;margin-top:4px;flex-wrap:wrap}
.btn-ghost{background:transparent;border:none;color:var(--jungle);font-size:12px;font-weight:600;cursor:pointer;padding:0;text-decoration:underline}
/* verify */
.verify-card{background:var(--card);border:1.5px solid var(--line);border-radius:10px;padding:14px;margin-bottom:12px;transition:.15s}
.verify-pass{border-color:#28a745;background:#f0f8f3}
.verify-keep{border-color:#28a745;background:#f0f8f3}
.verify-cut{opacity:.5}
.verify-legend{background:#f0f3f6;border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin-bottom:16px}
.verify-legend-hd{font-size:12.5px;color:#16202a;font-weight:600;margin-bottom:8px}
.verify-legend-row{display:flex;gap:8px;font-size:12.5px;color:#55636f;line-height:1.5;padding:2px 0}
.verify-legend-row b{color:#16202a;flex-shrink:0;min-width:130px}
.verify-decide{display:flex;gap:6px;flex-shrink:0}
.vd-btn{font-size:12px;font-weight:700;padding:5px 15px;border-radius:7px;border:1.5px solid var(--line);background:#fff;color:var(--muted);cursor:pointer;transition:.12s}
.vd-keep:hover{border-color:#28a745;color:#1a7a35}
.vd-keep.on{background:#28a745;border-color:#28a745;color:#fff}
.vd-cut:hover{border-color:#c0392b;color:#c0392b}
.vd-cut.on{background:#c0392b;border-color:#c0392b;color:#fff}
.verify-card-hd{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:10px}
.verify-hd-main{min-width:0}
.verify-title{position:relative;display:inline-flex;align-items:center;gap:6px;font-size:15px;font-weight:700;color:#16202a;line-height:1.3}
.verify-tip-icon{font-size:12px;color:var(--muted);cursor:help}
.verify-tip{position:absolute;bottom:calc(100% + 8px);left:0;width:max-content;max-width:380px;background:#16202a;color:#fff;font-weight:400;font-size:12px;line-height:1.5;padding:9px 11px;border-radius:8px;box-shadow:0 6px 22px rgba(0,0,0,.2);opacity:0;visibility:hidden;transform:translateY(4px);transition:.12s;z-index:30;white-space:normal}
.verify-title:hover .verify-tip{opacity:1;visibility:visible;transform:translateY(0)}
.verify-meta{font-size:12px;color:var(--muted);margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.verify-status{font-size:12px;font-weight:700;color:var(--muted);white-space:nowrap;flex-shrink:0}
.verify-chk{display:flex;align-items:flex-start;gap:8px;font-size:12.5px;margin-bottom:8px;cursor:pointer}
.verify-chk input{margin-top:2px;flex-shrink:0}
/* backlog */
.backlog-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.backlog-item{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;display:flex;flex-direction:column}
.backlog-item-topic{font-weight:700;font-size:14px;line-height:1.4;margin-bottom:2px;color:#001026}
.bl-title{position:relative;display:inline-flex;align-items:flex-start;gap:5px;font-weight:700;font-size:14px;line-height:1.4;margin-bottom:2px;color:#001026;cursor:default}
.bl-tip-icon{font-size:11px;color:var(--muted);cursor:help;font-weight:400}
.bl-tip{position:absolute;top:calc(100% + 6px);left:0;width:max-content;max-width:300px;background:#16202a;color:#fff;font-weight:400;font-size:12px;line-height:1.5;padding:9px 11px;border-radius:8px;box-shadow:0 6px 22px rgba(0,0,0,.2);opacity:0;visibility:hidden;transition:.12s;z-index:40;white-space:normal}
.bl-title:hover .bl-tip{opacity:1;visibility:visible}
.backlog-item-sub{font-size:11px;color:#9aa6b1;margin-bottom:8px}
/* backlog: add your own idea (ideas conceived outside the tool, e.g. from the newsletter pipeline) */
.blf-wrap{margin-bottom:18px}
.blf-toggle{background:var(--jungle);color:#fff;border:none;border-radius:9px;padding:9px 16px;font-size:13px;font-weight:700;cursor:pointer;font-family:inherit}
.blf-toggle:hover{background:#0d2e17}
.blf-toggle:focus-visible{outline:2px solid var(--ocean);outline-offset:2px}
.blf-form{display:none;background:var(--card);border:1px solid var(--line);border-left:3px solid var(--jungle);border-radius:10px;padding:16px 18px;margin-top:12px}
.blf-form.open{display:block}
.blf-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-bottom:12px}
.blf-field{display:flex;flex-direction:column;gap:4px;min-width:0}
.blf-field label{font-size:11px;letter-spacing:.6px;text-transform:uppercase;color:var(--muted);font-weight:700}
.blf-field input,.blf-field select,.blf-field textarea{width:100%;padding:8px 11px;border:1.5px solid var(--line);border-radius:8px;font-size:13.5px;font-family:inherit;outline:none;background:#fff;color:#16202a}
.blf-field input:focus,.blf-field select:focus,.blf-field textarea:focus{border-color:var(--jungle)}
.blf-field textarea{resize:vertical;min-height:62px;line-height:1.5}
.blf-hint{display:block;font-size:11px;color:#9aa6b1;font-weight:400;text-transform:none;letter-spacing:0;margin-top:2px}
.blf-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.blf-save{background:var(--jungle);color:#fff;border:none;border-radius:9px;padding:9px 18px;font-size:13px;font-weight:700;cursor:pointer;font-family:inherit}
.blf-save:disabled{opacity:.55;cursor:default}
.blf-cancel{background:none;border:none;color:var(--muted);font-size:13px;cursor:pointer;font-family:inherit;text-decoration:underline;padding:0}
.blf-msg{font-size:12.5px;font-weight:700}
.blf-msg.ok{color:#1c7a45}
.blf-msg.err{color:#c0392b}
.tw-idea-ctx{background:#f0f8f3;border:1px solid #cfe7d8;border-left:3px solid var(--jungle);border-radius:8px;padding:12px 14px;margin:6px 0 16px}
.tw-ctx-lbl{font-size:10px;letter-spacing:1px;text-transform:uppercase;color:var(--jungle);font-weight:700;margin-bottom:5px}
.tw-suggest{background:#fbfaf5;border:1px solid #e8dfc0;border-left:3px solid #b8933f;border-radius:8px;padding:12px 14px;margin:0 0 16px}
.tw-suggest-hd{font-size:10px;letter-spacing:1px;text-transform:uppercase;color:#8a6d2b;font-weight:700;margin-bottom:6px}
.tw-suggest-regen{color:#8a6d2b;text-decoration:underline;cursor:pointer}
.tw-suggest-regen:hover{color:#6b5420}
.tw-suggest-loading{font-size:12.5px;color:var(--muted);display:flex;align-items:center;gap:8px}
.tw-suggest-row{font-size:12.5px;color:#33414d;margin-bottom:5px;line-height:1.5}
.tw-suggest-lbl{font-weight:700;color:#16202a;margin-right:6px}
.tw-suggest-gap{background:#113a1e;color:#fff;font-size:11px;font-weight:700;padding:2px 9px;border-radius:8px;text-transform:capitalize}
.tw-suggest-why{font-size:12.5px;color:#55636f;line-height:1.5;margin-bottom:8px}
.tw-suggest-mc{margin:0 0 4px;padding-left:18px;font-size:12.5px;color:#33414d;line-height:1.6}
.tw-confirm-box{background:#eef4fa;border:1px solid #cdddec;border-left:3px solid var(--ocean);border-radius:8px;padding:12px 14px}
.tw-ctx-title{font-size:16px;font-weight:700;color:#16202a;line-height:1.3;margin-bottom:6px}
.tw-ctx-meta{font-size:12px;color:#55636f;display:flex;align-items:center;gap:6px;margin-bottom:6px}
.tw-ctx-notes{font-size:12.5px;color:#44525e;line-height:1.5}
.backlog-item-meta{font-size:12px;color:#6a7785;margin-bottom:10px}
.backlog-item-meta span{display:inline-block;background:#eef1f4;padding:2px 8px;border-radius:6px;margin-right:6px}
.backlog-item-actions{display:flex;gap:6px;margin-top:auto}
.backlog-item-actions button{flex:1;padding:6px;font-size:11px;font-weight:700;border:1px solid var(--line);background:#fff;border-radius:6px;cursor:pointer;transition:.12s}
.backlog-item-actions button:hover{background:#f6f8fa;border-color:var(--jungle)}
.backlog-item-actions .btn-develop{background:var(--jungle);color:#fff;border-color:var(--jungle)}
.backlog-item-actions .btn-develop:hover{background:#0d2817}
.backlog-item-actions .btn-resume{background:#269e60;border-color:#269e60}
.backlog-item-actions .btn-resume:hover{background:#1f8450}
/* workshop */
.spinner{width:30px;height:30px;border:3px solid var(--line);border-top-color:var(--jungle);border-radius:50%;animation:spin .7s linear infinite;margin:0 auto 14px}
@keyframes spin{to{transform:rotate(360deg)}}
.loading-box{text-align:center;padding:60px 20px;color:var(--muted)}
.loading-box p{margin-bottom:4px;font-size:13.5px}
.loading-box .sub{font-size:12px}
.step-hd{display:flex;align-items:center;gap:9px;font-size:13px;font-weight:700;margin-bottom:11px}
.step-num{background:var(--jungle);color:#fff;width:21px;height:21px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:10px;font-weight:800;flex-shrink:0}
/* pick cards */
.pick-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:9px;margin-bottom:6px}
.pick-card{background:var(--card);border:2px solid var(--line);border-radius:9px;padding:12px 13px;cursor:pointer;transition:.12s}
.pick-card:hover{border-color:#b9d2c4}
.pick-card.selected{border-color:var(--jungle);background:#f0f8f3}
.pc-title{font-weight:700;font-size:13px;margin-bottom:3px;line-height:1.3}
.pc-angle{font-size:11.5px;color:#55636f;line-height:1.4}
.pc-edge{font-size:11px;color:#3a4750;line-height:1.4;margin-top:7px;padding-top:7px;border-top:1px dashed var(--line)}
.pc-edge-lbl{font-weight:800;color:var(--jungle);text-transform:uppercase;font-size:9px;letter-spacing:.5px}
.pc-rec{font-size:10px;font-weight:700;color:var(--jungle);margin-top:5px}
.type-badge{display:inline-block;font-size:9px;font-weight:800;color:#fff;padding:2px 7px;border-radius:10px;text-transform:capitalize;margin-bottom:5px}
/* base on original idea */
.orig-box{padding:14px 16px;background:#f0f8f3;border:2px solid #b9d2c4;border-radius:10px;cursor:pointer;transition:.12s}
.orig-box:hover{border-color:var(--jungle)}
.orig-lbl{font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:.5px;color:var(--jungle);margin-bottom:4px}
.orig-title{font-size:14.5px;font-weight:700;line-height:1.3;margin-bottom:4px}
.orig-note{font-size:12px;color:#55636f}
.or-sep{text-align:center;font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;font-weight:700;margin:16px 0 12px}
.broad-tag{background:var(--jungle);color:#fff;font-size:9px;font-weight:800;padding:2px 7px;border-radius:20px;text-transform:uppercase;letter-spacing:.4px}
/* write your own idea */
.custom-box{margin-top:14px;padding:13px 15px;background:var(--card);border:1px dashed #c4ccd4;border-radius:10px}
.custom-lbl{font-size:12.5px;font-weight:700;color:#3a4750;margin-bottom:8px}
.custom-ta{width:100%;padding:9px 12px;border:1.5px solid var(--line);border-radius:8px;font-size:13px;font-family:inherit;resize:vertical;outline:none;margin-bottom:9px}
.custom-ta:focus{border-color:var(--jungle)}
.own-tag{background:#5f3f8a;color:#fff;font-size:9px;font-weight:800;padding:2px 7px;border-radius:20px;text-transform:uppercase;letter-spacing:.4px}
/* selected concept strip */
.sel-strip{background:#eef4f0;border:1px solid #b9d2c4;border-radius:9px;padding:11px 14px;margin-bottom:4px}
.sel-strip-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.sel-strip-title{font-weight:700;font-size:13.5px}
.sel-strip-angle{font-size:12px;color:#55636f;margin-top:3px}
.change-link{font-size:11.5px;color:var(--jungle);cursor:pointer;margin-left:auto;text-decoration:underline;white-space:nowrap}
.write-bar{margin-top:24px;padding-top:16px;border-top:1px solid var(--line);display:flex;align-items:center;gap:12px}
/* brief */
.sec{margin-bottom:22px}
.sec-label{font-size:10.5px;letter-spacing:1.2px;text-transform:uppercase;color:var(--muted);font-weight:700;margin-bottom:6px}
.sec-body{background:var(--card);border:1px solid var(--line);border-radius:9px;padding:14px 16px}
.sec-body p{margin-bottom:7px;font-size:14px}.sec-body p:last-child{margin-bottom:0}
.sec-body h2{font-size:15px;font-weight:700;margin:12px 0 5px;color:var(--ocean)}
.sec-body h3{font-size:13.5px;font-weight:700;margin:10px 0 4px;color:#1a4030}
.sec-body h4{font-size:12.5px;font-weight:700;margin:9px 0 3px}
.sec-body ul{margin:5px 0 5px 18px}.sec-body li{font-size:13.5px;margin-bottom:3px}
.sec-body hr{border:none;border-top:1px solid var(--line);margin:10px 0}
.short-item{border-left:3px solid var(--jungle);padding:7px 11px;margin-bottom:8px}
.short-hook{font-weight:700;font-size:13.5px;margin-bottom:2px}
.short-meta{font-size:11.5px;color:var(--muted)}
.li-post{background:#f0f4f8;border-radius:8px;padding:10px 13px;margin-bottom:9px;font-size:13px;white-space:pre-wrap;line-height:1.55}
/* thumbnails + workshop */
.thumbs-box{margin-top:24px;padding-top:16px;border-top:1px solid var(--line)}
.winners-note{font-size:12px;color:var(--muted);margin:2px 0 10px}
.winners-pattern{margin:0 0 14px;display:flex;flex-direction:column;gap:8px}
.wp-block{background:#f0f8f3;border:1px solid #b9d2c4;border-radius:9px;padding:10px 13px;font-size:13px;line-height:1.5;color:#16202a}
.wp-lbl{display:block;font-size:10px;font-weight:800;text-transform:uppercase;letter-spacing:.5px;color:var(--jungle);margin-bottom:3px}
.winners-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px}
.winner-card{display:block;border:1px solid var(--line);border-radius:9px;overflow:hidden;background:var(--card);text-decoration:none;transition:.12s}
.winner-card:hover{border-color:var(--jungle);transform:translateY(-2px)}
.winner-img{width:100%;display:block;aspect-ratio:16/9;object-fit:cover;background:#eef1f4}
.winner-meta{padding:6px 9px;font-size:11px;color:#55636f;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.winner-x{font-weight:800;color:var(--jungle)}
.thumb-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px}
.thumb-card{border:1px solid var(--line);border-radius:9px;overflow:hidden;background:var(--card)}
.thumb-img{width:100%;display:block;aspect-ratio:16/9;object-fit:cover}
.thumb-dl{display:block;text-align:center;padding:7px;font-size:12px;font-weight:700;color:var(--jungle);text-decoration:none;border-top:1px solid var(--line)}
.thumb-dl:hover{background:#f0f8f3}
/* stored thumbnail gallery (uploaded, built externally) */
.thumb-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-bottom:10px}
.thumb-gallery:empty{display:none}
.thumb-gallery-item{position:relative;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--card)}
.thumb-gallery-final{border:2px solid var(--jungle)}
.thumb-gallery-img{width:100%;display:block;aspect-ratio:16/9;object-fit:cover}
.thumb-gallery-del{position:absolute;top:4px;right:4px;width:20px;height:20px;border-radius:50%;border:none;background:rgba(0,0,0,.6);color:#fff;font-size:13px;line-height:1;cursor:pointer;display:flex;align-items:center;justify-content:center;padding:0}
.thumb-gallery-del:hover{background:#c0392b}
.thumb-gallery-final-btn{position:absolute;bottom:4px;left:4px;right:24px;font-size:10px;font-weight:700;padding:2px 6px;border-radius:5px;border:none;background:rgba(0,0,0,.6);color:#fff;cursor:pointer;text-align:left}
.thumb-gallery-final .thumb-gallery-final-btn{background:var(--jungle)}
.thumb-gallery-final-btn:hover{background:rgba(0,0,0,.8)}
/* script workshop (intro + outline) */
.script-section{border-top:1px solid var(--line);margin-top:20px;padding-top:16px}
.script-section-hd{font-size:14px;font-weight:700;color:var(--ocean);margin-bottom:10px;display:flex;align-items:center}
.script-columns{display:flex;gap:20px;align-items:flex-start;border-top:1px solid var(--line);margin-top:20px;padding-top:16px}
.script-columns .script-section{flex:1;min-width:0;border-top:none;margin-top:0;padding-top:0}
.script-help{font-size:11.5px;color:var(--muted);line-height:1.5;margin:2px 0 6px}
/* thumbnail workshop steps */
.tw-phase{border-top:1px solid var(--line);margin-top:22px;padding-top:18px}
.tw-phase-hdr{display:flex;align-items:center;gap:9px;margin-bottom:10px}
.tw-step-badge{background:var(--jungle);color:#fff;font-size:10px;font-weight:800;padding:3px 8px;border-radius:20px;white-space:nowrap}
.tw-phase-hdr strong{font-size:14px;color:var(--ocean)}
.tw-note{font-size:12.5px;color:var(--muted);margin:0 0 12px}
.tw-field{margin-bottom:12px}
.tw-lbl{display:block;font-size:11px;font-weight:700;color:var(--ocean);margin-bottom:4px;text-transform:uppercase;letter-spacing:.3px}
.tw-input{width:100%;padding:9px 12px;border:1.5px solid var(--line);border-radius:8px;font-size:13px;outline:none;box-sizing:border-box}
.tw-textarea{width:100%;padding:9px 12px;border:1.5px solid var(--line);border-radius:8px;font-size:13px;outline:none;box-sizing:border-box;resize:vertical;line-height:1.5;font-family:inherit}
.tw-ref{background:#f6f8fa;border:1px solid var(--line);border-radius:9px;padding:14px 16px;margin-top:18px}
.tw-ref-h{font-size:14px;font-weight:700;color:#16202a;margin-bottom:4px}
.tw-ref-intro{font-size:12.5px;color:var(--muted);margin-bottom:12px;line-height:1.5}
.tw-ref-sec{font-size:12.5px;color:#33414d;line-height:1.65;margin-bottom:11px}
.tw-ref-sec b{color:#16202a}
.tw-input:focus{border-color:var(--jungle)}
.tw-sel{width:100%;padding:9px 12px;border:1.5px solid var(--line);border-radius:8px;font-size:13px;outline:none;background:#fff;cursor:pointer}
.tw-advance{margin-top:14px;display:flex;align-items:center;gap:12px}
.tw-pick-note{font-size:12px;color:var(--muted)}
.tw-concepts-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:10px;margin-bottom:16px}
.tw-cc{border:1.5px solid var(--line);border-radius:9px;padding:12px 13px;background:var(--card);cursor:pointer;transition:.12s;position:relative}
.tw-cc:hover{border-color:#aac9b8}
.tw-cc.tw-cc-sel{border-color:var(--jungle);background:#f0f8f3}
.tw-cc-num{font-size:10px;font-weight:800;color:var(--muted);margin-bottom:5px}
.tw-cc-yours{background:#269e60;color:#fff;font-size:9px;font-weight:700;padding:1px 6px;border-radius:8px;text-transform:uppercase;letter-spacing:.5px;margin-left:6px}
.tw-cc-label{font-size:13px;font-weight:700;line-height:1.4;color:#16202a;margin:0 0 6px;padding-right:44px}
.tw-cc-more{margin:0 0 4px}
.tw-cc-more>summary{font-size:11px;color:var(--muted);cursor:pointer;list-style:none;user-select:none}
.tw-cc-more>summary:hover{color:var(--jungle)}
.tw-cc-more[open]>summary{margin-bottom:6px}
.tw-cc-desc{font-size:12.5px;line-height:1.55;color:#16202a;margin:0 0 6px}
.tw-cc-gap{font-size:11px;color:var(--jungle);font-weight:600}
.tw-cc-chk{position:absolute;top:10px;right:10px;cursor:pointer;font-size:11px;color:var(--muted);display:flex;align-items:center;gap:4px}
.tw-build-section{margin-bottom:24px}
.tw-build-desc{font-size:12px;color:var(--muted);margin-bottom:8px;font-style:italic}
.tw-checklist{background:#f0f8f3;border:1px solid #b9d2c4;border-radius:9px;padding:14px 16px;margin-top:20px}
.tw-cl-hdr{font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:.4px;color:var(--jungle);margin-bottom:10px}
.tw-cl-item{display:flex;align-items:flex-start;gap:8px;font-size:13px;color:#16202a;margin-bottom:8px;cursor:pointer;line-height:1.5}
.tw-cl-item input{margin-top:2px;flex-shrink:0}
.tw-launch-note{margin-top:14px;font-size:12.5px;color:var(--muted);line-height:1.6}
.deliver-bar{margin-top:24px;padding-top:16px;border-top:1px solid var(--line);display:flex;align-items:center;gap:12px}
.delivered-box{text-align:center;padding:50px 20px}
.delivered-box p{font-size:17px;font-weight:700;color:var(--jungle);margin-bottom:8px}
.delivered-box .sub{font-size:13px;color:var(--muted)}
/* shared btn */
.btn{display:inline-flex;align-items:center;padding:8px 18px;border-radius:8px;font-size:13px;font-weight:700;cursor:pointer;border:none;transition:.12s}
.btn-primary{background:var(--jungle);color:#fff}.btn-primary:hover{background:#1a5530}
.btn-primary:disabled{background:#b0c4b8;cursor:default}
.btn-secondary{background:#fff;color:var(--jungle);border:1.5px solid var(--jungle)}.btn-secondary:hover{background:#f0f8f3}
.btn-secondary:disabled{border-color:#b0c4b8;color:#b0c4b8;cursor:default}
#no-results{color:var(--muted);padding:30px 0;text-align:center;display:none}
</style>
</head>
<body>
<header>
  <div class="hd-inner">
    <div>
      <div class="eyebrow">Content Engine</div>
      <div class="hd-title">Content Engine</div>
    </div>
    <div class="hd-sub">{{TOTAL}} ideas &middot; {{NQ}} questions &middot; {{TS}}</div>
  </div>
</header>

<div id="tab-bar">
  <button id="tab-btn-ideas" class="tab-btn active" onclick="switchTab('ideas')">Inspiration</button>
  <button id="tab-btn-archive" class="tab-btn" onclick="switchTab('archive')">Archive</button>
  <button id="tab-btn-backlog" class="tab-btn" onclick="switchTab('backlog')">Ideas backlog</button>
  <button id="tab-btn-sources" class="tab-btn" onclick="switchTab('sources')">Sources</button>
  <button id="tab-btn-key" class="tab-btn" onclick="switchTab('key')">Formats &amp; angles</button>
</div>

<div id="content">
  <div id="panel-ideas" class="tab-panel active">
    <div class="lens-bar">
      <span class="lens-lbl">Lens:</span>
      <button id="lens-btn-learn" class="lens-btn active" onclick="setLens('learn')">📚 Learn <em>freshest from your sources</em></button>
      <button id="lens-btn-ideas" class="lens-btn" onclick="setLens('ideas')">💡 Ideas <em>best video potential</em></button>
    </div>
    <div class="search-bar">
      <input type="search" id="q" placeholder="Filter ideas..." oninput="filterIdeas()" autocomplete="off">
      <label class="chk"><input type="checkbox" id="f-new" onchange="filterIdeas()"> New this run only</label>
    </div>
    <div class="type-bar">
      <span class="type-bar-lbl">Source:</span>
      <label class="chk"><input type="checkbox" class="src-filter" value="video" checked onchange="filterIdeas()"> Video</label>
      <label class="chk"><input type="checkbox" class="src-filter" value="search" checked onchange="filterIdeas()"> Search</label>
      <label class="chk"><input type="checkbox" class="src-filter" value="news" checked onchange="filterIdeas()"> Articles</label>
      <label class="chk"><input type="checkbox" class="src-filter" value="comments" checked onchange="filterIdeas()"> Comments</label>
      <label class="chk"><input type="checkbox" class="src-filter" value="question" checked onchange="filterIdeas()"> Questions</label>
      <span class="add-toggles">
        <button class="btn-toggle-add" onclick="toggleAddBox('addq')">+ Add question</button>
        <button class="btn-toggle-add" onclick="toggleAddBox('addsrc')">+ Add source</button>
      </span>
    </div>
    <div class="addq-bar" id="addq-bar" style="display:none">
      <input type="text" id="addq" class="addq-input" placeholder="Add your own question (e.g. how do I get my startup into AI search results?)" onkeydown="if(event.key==='Enter')addQuestion()">
      <select id="addq-cluster" class="addq-cluster cluster-select"></select>
      <button class="btn btn-primary" onclick="addQuestion()">Add question</button>
    </div>
    <div class="addsrc-bar" id="addsrc-bar" style="display:none">
      <input type="text" id="addsrc" class="addsrc-input" placeholder="Paste a link to add a source (a YouTube channel/video, or a blog/site URL)" onkeydown="if(event.key==='Enter')addSource()">
      <input type="text" id="addsrc-label" class="addsrc-input" placeholder="Name it yourself (optional)" style="flex:0 0 200px;min-width:0">
      <select id="addsrc-cluster" class="addq-cluster cluster-select"></select>
      <button class="btn btn-primary" onclick="addSource()">Add source</button>
    </div>
    <div id="addsrc-msg" class="addsrc-msg"></div>
    <div id="clusters">{{CLUSTERS}}</div>
    <div id="no-results">No ideas match that filter.</div>
  </div>

  <div id="panel-archive" class="tab-panel">
    <h2>Archive</h2>
    <p style="font-size:13px;color:#6a7785;margin-bottom:18px">Your saved reading list &mdash; bookmarked learning, separate from the video backlog.</p>
    <div id="archive-grid" class="backlog-grid">
      <p style="color:#6a7785;padding:30px 0">Loading archive...</p>
    </div>
  </div>

  <div id="panel-backlog" class="tab-panel">
    <h2>Ideas backlog</h2>
    <p style="font-size:13px;color:#6a7785;margin-bottom:18px">Validated ideas ready to develop. Click any idea to start creating a video.</p>
    <div class="blf-wrap">
      <button type="button" class="blf-toggle" onclick="toggleOwnIdea()">+ Add your own idea</button>
      <div id="blf-form" class="blf-form">
        <div class="blf-row">
          <div class="blf-field">
            <label for="blf-headline">Video idea<span class="blf-hint">The video's identity. Becomes the label everywhere downstream.</span></label>
            <input id="blf-headline" type="text" placeholder="Most SaaS Founders Would Never Do This" autocomplete="off">
          </div>
          <div class="blf-field">
            <label for="blf-topic">Search topic<span class="blf-hint">What the tool searches YouTube for, to pull reference examples.</span></label>
            <input id="blf-topic" type="text" placeholder="SaaS pivot to done for you service" autocomplete="off">
          </div>
        </div>
        <div class="blf-row">
          <div class="blf-field">
            <label for="blf-format">Format</label>
            <select id="blf-format"></select>
          </div>
          <div class="blf-field">
            <label for="blf-angle">Angle</label>
            <select id="blf-angle"></select>
          </div>
          <div class="blf-field">
            <label for="blf-viewgoal">View goal</label>
            <input id="blf-viewgoal" type="number" min="1" step="1000" value="10000">
          </div>
        </div>
        <div class="blf-row">
          <div class="blf-field">
            <label for="blf-desc">Notes<span class="blf-hint">Optional. Carried into the thumbnail and script prompts as the chosen-idea context.</span></label>
            <textarea id="blf-desc" placeholder="Respona breakdown. Six-year plateau, demoted his own SaaS on the homepage, led with a done for you service, 4x revenue in a year."></textarea>
          </div>
        </div>
        <div class="blf-actions">
          <button type="button" id="blf-save" class="blf-save" onclick="saveOwnIdea()">Add to backlog</button>
          <button type="button" class="blf-cancel" onclick="toggleOwnIdea()">Cancel</button>
          <span id="blf-msg" class="blf-msg"></span>
        </div>
      </div>
    </div>
    <div id="backlog-grid" class="backlog-grid">
      <p style="color:#6a7785;padding:30px 0">Loading backlog...</p>
    </div>
  </div>

  <div id="panel-sources" class="tab-panel">
    <h2>Sources</h2>
    <p style="font-size:13px;color:#6a7785;margin-bottom:18px">Every keyword search, channel, and news feed the tool mines from, grouped by topic. Switch anything off if you don't like what it's sending you &mdash; takes effect on the next scan. Nothing is deleted, so you can always switch it back on.</p>
    <input type="search" id="sources-q" placeholder="Filter sources..." oninput="renderSources()" autocomplete="off" style="width:100%;padding:9px 14px;border:1.5px solid var(--line);border-radius:9px;font-size:13.5px;outline:none;margin-bottom:14px">
    <div id="sources-list"><p style="color:#6a7785;padding:30px 0">Loading sources...</p></div>
  </div>

  <div id="panel-key" class="tab-panel">
    <h2>Formats &amp; angles</h2>
    <p class="key-intro">Every video idea is <strong>topic + format + angle</strong>. At the generate step you tick which formats and angles the 10 base ideas may use. This is the reference for what each one means. It is the single source of truth: the same list drives the tick boxes and the prompt the model reads, and it grows over time.</p>
    <div id="key-formats"></div>
    <div id="key-angles"></div>
  </div>
</div>
<div id="undo-toast" class="undo-toast"></div>

<script>
const CLUSTER_COLORS = {{CLUSTER_COLORS}};
const CLUSTERS_LIST = {{CLUSTERS_LIST}};
const FORMAT_PALETTE = {{FORMAT_PALETTE}};
const ANGLE_PALETTE = {{ANGLE_PALETTE}};
const TYPE_COLORS = {
  'tutorial':'#1f6f43','framework':'#2f6f8f','insight':'#7a5c2e',
  'opinion':'#8a3030','case study':'#5f3f8a','customer success story':'#3f8f6f'
};

// ── tab management ───────────────────────────────────────────────────────────
function switchTab(id) {
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('panel-' + id).classList.add('active');
  document.getElementById('tab-btn-' + id).classList.add('active');
}

function closeTab(id, e) {
  e && e.stopPropagation();
  document.getElementById('tab-btn-' + id)?.remove();
  document.getElementById('panel-' + id)?.remove();
  switchTab('ideas');
}

// ── workshop state ───────────────────────────────────────────────────────────
const WS = {}; // key -> {concept, types, title, topic, viewGoal, topicData, baseIdeas, sourceId, mode}
const SESSIONS = {}; // source_id -> persisted research session (hydrated on page load)

window.addEventListener('DOMContentLoaded', async () => {
  try {
    const r = await fetch('/api/research-sessions');
    const d = await r.json();
    Object.assign(SESSIONS, d.sessions||{});
    markSavedSources();
  } catch(e){ console.error('Session load failed:', e); }
});

// Badge inspiration cards that already have saved research, so it's clear which resume.
function markSavedSources() {
  document.querySelectorAll('.explore-btn').forEach(btn => {
    const sid = String(btn.dataset.id);
    if(SESSIONS[sid] && !btn.dataset.savedMarked){
      btn.dataset.savedMarked = '1';
      btn.textContent = 'Resume ▸';
      btn.classList.add('explore-resume');
    }
  });
}

// Fire-and-forget persist of the current workshop's research + base-ideas progress.
function saveSession(n) {
  const w = WS[n];
  if(!w || !w.topic) return;
  const payload = {
    source_id: String(n),
    topic: w.topic,
    view_goal: w.viewGoal || 0,
    title: w.title || '',
    topic_data: w.topicData || null,
    base_ideas: w.baseIdeas || null,
    formats: w.formats || null,
    angles: w.angles || null,
  };
  SESSIONS[String(n)] = {...payload, updated_at: new Date().toISOString()};
  fetch('/api/research-session',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(payload)}).catch(e=>console.error('Session save failed:',e));
}

// Rebuild a workshop from its saved session. Returns true if one existed.
function restoreSession(n) {
  const s = SESSIONS[String(n)];
  if(!s || !s.topic_data) return false;
  WS[n].topic = s.topic;
  WS[n].viewGoal = s.view_goal;
  WS[n].topicData = s.topic_data;
  WS[n].competitorVideos = s.topic_data.videos||[];
  if(s.formats) WS[n].formats = s.formats;
  if(s.angles)  WS[n].angles  = s.angles;
  const tinp=document.getElementById('tr-topic-'+n); if(tinp) tinp.value=s.topic;
  const ginp=document.getElementById('tr-goal-'+n); if(ginp) ginp.value=s.view_goal;
  renderTopicResults(n, s.topic_data);
  if(s.base_ideas && s.base_ideas.length){
    WS[n].baseIdeas = s.base_ideas;
    renderBaseIdeas(n);
    ph(n,'base-ideas');
  } else {
    ph(n,'topic-results');
  }
  return true;
}

function _openTab(id, label, panelHTML) {
  const short = label.length > 24 ? label.slice(0,24)+'…' : label;
  const tabBtn = document.createElement('button');
  tabBtn.id = 'tab-btn-' + id;
  tabBtn.className = 'tab-btn';
  tabBtn.onclick = () => switchTab(id);
  tabBtn.innerHTML = short + '<span class="tab-close" onclick="closeTab(\\''+id+'\\',event)">×</span>';
  document.getElementById('tab-bar').appendChild(tabBtn);
  const panel = document.createElement('div');
  panel.id = 'panel-' + id;
  panel.className = 'tab-panel';
  panel.innerHTML = panelHTML;
  document.getElementById('content').appendChild(panel);
  switchTab(id);
}

function openWorkshop(srcBtn) {
  const n = srcBtn.dataset.id;
  const title = srcBtn.dataset.title;
  const cluster = srcBtn.dataset.cluster;
  const id = 'w' + n;
  if (document.getElementById('panel-' + id)) { switchTab(id); return; }
  WS[n] = {concept:null, types:selectedTypes(), title:title, sourceId:n, mode:'inspire'};
  _openTab(id, title, mkWorkshopHTML(n, title, cluster));
  _setupWorkshopHandlers(n);
  if(!restoreSession(n)) enterTopicResearch(n);
}

// ── workshop flow ────────────────────────────────────────────────────────────

function _setupWorkshopHandlers(n) {
  const $ = id => document.getElementById(id);
  const on = (id, fn) => { const el = $(id); if(el) el.onclick = fn; };
  on('tr-run-btn-'+n,    () => runTopicResearch(n));
  on('tr-change-btn-'+n, () => enterTopicResearch(n));
  on('bi-back-btn-'+n,   () => ph(n,'topic-results'));
  on('bi-regen-btn-'+n,  () => regenerateUnlocked(n));
  on('bi-verify-btn-'+n, () => enterVerify(n));
  on('verify-back-btn-'+n, () => ph(n,'base-ideas'));
  on('verify-add-btn-'+n,  () => addToBacklog(n));
  // Thumbnail upload is bound HERE as well as in loadDevWorkspace, because resuming an
  // idea that already has script work jumps straight to the script phase and never runs
  // enterThumbnail - which used to leave this button with no handler at all.
  const upBtn = $('thumb-upload-btn-'+n), upInput = $('thumb-upload-input-'+n);
  if(upBtn && upInput){
    upBtn.onclick = () => upInput.click();
    upInput.onchange = () => uploadThumbnails(n);
  }
}

const ALL_PHASES = ['topic-research','topic-results','base-ideas','verify','loading','concepts','thumbnail','script','building','brief','delivered'];
function ph(n, name) {
  ALL_PHASES.forEach(p => {
    const el = document.getElementById('ph-'+p+'-'+n);
    if(el) el.style.display = p===name ? 'block' : 'none';
  });
}

// ── inspire flow: topic research → base ideas → verify ────────────────────────

function enterTopicResearch(n) {
  ph(n,'topic-research');
}

async function runTopicResearch(n) {
  const topic = (document.getElementById('tr-topic-'+n).value||'').trim();
  const viewGoal = parseInt(document.getElementById('tr-goal-'+n).value||'10000',10);
  if(!topic){ document.getElementById('tr-topic-'+n).focus(); return; }
  WS[n].topic = topic;
  WS[n].viewGoal = viewGoal;
  ph(n,'topic-results');
  const cont = document.getElementById('tr-results-'+n);
  cont.innerHTML = '<div class="loading-box"><div class="spinner"></div><p>Searching YouTube for "'+esc(topic)+'"...</p></div>';
  try {
    const r = await fetch('/api/topic-research',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({topic, view_goal:viewGoal})});
    const d = await r.json();
    if(d.error){cont.innerHTML='<p style="color:#c0392b">Error: '+esc(d.error)+'</p>'; return;}
    WS[n].topicData = d;
    WS[n].competitorVideos = d.videos||[];
    renderTopicResults(n, d);
    saveSession(n);
  } catch(e){cont.innerHTML='<p style="color:#c0392b">Error: '+esc(e.message)+'</p>';}
}

function renderTopicResults(n, d) {
  const cont = document.getElementById('tr-results-'+n);
  WS[n].allVideos = d.videos || [];
  const goalFmt = d.view_goal ? d.view_goal.toLocaleString() : '';
  cont.innerHTML = '';

  // Stat boxes (clickable filters)
  const statsDiv = document.createElement('div');
  statsDiv.className = 'tr-stats';
  [
    {key:'all',    count:d.total_videos, label:'videos analysed', good:false},
    {key:'goal',   count:d.hit_goal,     label:'hit '+goalFmt+' views', good:d.hit_goal>0},
    {key:'outlier',count:d.outliers,     label:'outliers', good:d.outliers>0},
  ].forEach(s => {
    const box = document.createElement('div');
    box.id = 'tr-stat-'+s.key+'-'+n;
    box.className = 'tr-stat' + (s.good ? ' tr-stat-good' : '');
    box.innerHTML = '<span class="tr-stat-n">'+s.count+'</span><span class="tr-stat-l">'+s.label+'</span>';
    box.onclick = () => setVideoFilter(n, s.key);
    statsDiv.appendChild(box);
  });
  cont.appendChild(statsDiv);

  // Section label + small-channels checkbox
  const lblRow = document.createElement('div');
  lblRow.style = 'display:flex;align-items:center;justify-content:space-between;margin-bottom:8px';
  const lbl = document.createElement('div');
  lbl.className = 'tr-section-lbl';
  lbl.style = 'margin-bottom:0';
  lbl.textContent = 'What competitors have done:';
  const chkWrap = document.createElement('label');
  chkWrap.style = 'display:flex;align-items:center;gap:5px;font-size:12px;color:#6a7785;cursor:pointer;user-select:none;white-space:nowrap';
  const chk = document.createElement('input');
  chk.type = 'checkbox';
  chk.id = 'tr-small-chk-'+n;
  chk.checked = true;
  WS[n].smallOnly = true;
  chk.onchange = () => { WS[n].smallOnly = chk.checked; renderVideoList(n, WS[n].videoFilter||'all'); };
  chkWrap.appendChild(chk);
  chkWrap.appendChild(document.createTextNode('Small channels only (<100K subs)'));
  lblRow.appendChild(lbl);
  lblRow.appendChild(chkWrap);
  cont.appendChild(lblRow);

  // Video list container
  const listDiv = document.createElement('div');
  listDiv.id = 'tr-video-list-'+n;
  listDiv.className = 'tr-video-list';
  cont.appendChild(listDiv);

  // Signal + generate button
  const potential = d.outliers >= 1 || d.hit_goal >= 3;
  const signal = document.createElement('div');
  signal.className = 'tr-signal ' + (potential ? 'tr-signal-go' : 'tr-signal-warn');
  signal.textContent = potential
    ? 'This topic has potential. Generate your 10 base ideas.'
    : 'Low signal on this topic. You can still proceed, but consider adjusting the topic or goal.';
  cont.appendChild(signal);

  // Format + angle pickers (which the 10 ideas may use). Built from the server palettes,
  // so adding a format/angle in prompts.py shows up here automatically.
  if(!WS[n].formats) WS[n].formats = FORMAT_PALETTE.filter(f=>f.default).map(f=>f.key);
  if(!WS[n].angles)  WS[n].angles  = ANGLE_PALETTE.filter(a=>a.default).map(a=>a.key);
  cont.appendChild(mkPickerBar(n, 'Formats', FORMAT_PALETTE, 'formats'));
  cont.appendChild(mkPickerBar(n, 'Angles', ANGLE_PALETTE, 'angles'));

  const btn = document.createElement('button');
  btn.className = 'btn btn-primary';
  btn.textContent = 'Generate 10 ideas →';
  btn.onclick = () => generateBaseIdeas(n);
  cont.appendChild(btn);

  // Default: show all
  setVideoFilter(n, 'all');
}

// A labelled row of tick boxes bound to WS[n][stateKey]. title shown as the dim label.
function mkPickerBar(n, title, palette, stateKey) {
  const bar = document.createElement('div');
  bar.style = 'display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:12px 0 2px;font-size:12.5px';
  const lbl = document.createElement('span');
  lbl.style = 'font-weight:600;color:#6a7785;margin-right:2px';
  lbl.textContent = title + ' to generate:';
  bar.appendChild(lbl);
  palette.forEach(item => {
    const lab = document.createElement('label');
    lab.style = 'display:flex;align-items:center;gap:4px;cursor:pointer;user-select:none';
    lab.title = item.desc || '';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.value = item.key;
    cb.checked = WS[n][stateKey].includes(item.key);
    cb.onchange = () => {
      WS[n][stateKey] = [...bar.querySelectorAll('input:checked')].map(x => x.value);
      saveSession(n);
    };
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(item.label));
    bar.appendChild(lab);
  });
  return bar;
}

function setVideoFilter(n, filter) {
  WS[n].videoFilter = filter;
  ['all','goal','outlier'].forEach(k => {
    const el = document.getElementById('tr-stat-'+k+'-'+n);
    if (el) el.classList.toggle('tr-stat-active', k === filter);
  });
  renderVideoList(n, filter);
}

function fmtSubs(n) {
  if (!n) return '';
  if (n >= 1000000) return (n/1000000).toFixed(1)+'M subs';
  if (n >= 1000) return Math.round(n/1000)+'K subs';
  return n+' subs';
}

function timeAgo(isoStr) {
  if (!isoStr) return '';
  const now = Date.now();
  const then = new Date(isoStr).getTime();
  if (isNaN(then)) return '';
  const days = Math.round((now - then) / 86400000);
  if (days < 7) return days <= 1 ? '1 day ago' : days+' days ago';
  const weeks = Math.round(days / 7);
  if (weeks < 5) return weeks === 1 ? '1 week ago' : weeks+' weeks ago';
  const months = Math.round(days / 30);
  if (months < 12) return months === 1 ? '1 month ago' : months+' months ago';
  const years = Math.round(days / 365);
  return years === 1 ? '1 year ago' : years+' years ago';
}

function renderVideoList(n, filter) {
  const listDiv = document.getElementById('tr-video-list-'+n);
  if (!listDiv) return;
  const all = WS[n].allVideos || [];
  let vids = filter === 'goal'    ? all.filter(v => v.hits_goal)
           : filter === 'outlier' ? all.filter(v => v.is_outlier)
           : all;
  if (WS[n].smallOnly) {
    vids = vids.filter(v => !v.subscriber_count || v.subscriber_count < 100000);
  }
  if (!vids.length) {
    listDiv.innerHTML = '<p style="color:#6a7785;padding:12px 0;font-size:13px">No videos in this category.</p>';
    return;
  }
  let html = '';
  vids.forEach(vid => {
    const viewStr = vid.view_count>=1000 ? Math.round(vid.view_count/1000)+'K' : vid.view_count;
    const subsStr = fmtSubs(vid.subscriber_count);
    const agoStr = timeAgo(vid.published_at);
    const subsPart = subsStr ? ' • '+subsStr+(agoStr ? ' ('+agoStr+')' : '') : (agoStr ? ' • '+agoStr : '');
    const ratioBadge = vid.outlier_ratio !== null
      ? (vid.is_outlier
          ? '<span class="tr-badge tr-outlier">'+vid.outlier_ratio+'x</span>'
          : '<span class="tr-badge tr-ratio">'+vid.outlier_ratio+'x</span>')
      : '<span class="tr-badge tr-ratio" style="opacity:.5">no data</span>';
    const badges = ratioBadge
      + (vid.hits_goal ? '<span class="tr-badge tr-goal">hits goal</span>' : '');
    const thumbUrl = vid.video_id ? 'https://i.ytimg.com/vi/'+vid.video_id+'/mqdefault.jpg' : '';
    const thumbHtml = thumbUrl
      ? '<a href="'+esc(vid.url||'')+'" target="_blank"><img class="tr-video-thumb" src="'+thumbUrl+'" alt="" loading="lazy"></a>'
      : '';
    html += '<div class="tr-video-item">'
      + thumbHtml
      +'<div class="tr-video-body">'
      +'<a href="'+esc(vid.url||'')+'" target="_blank" class="tr-video-title">'+esc(vid.title)+'</a>'
      +'<div class="tr-video-meta">'+esc(vid.channel_title)+subsPart+' • '+viewStr+' views '+badges+'</div>'
      +'</div></div>';
  });
  listDiv.innerHTML = html;
}

async function generateBaseIdeas(n) {
  ph(n,'base-ideas');
  const grid = document.getElementById('bi-grid-'+n);
  grid.innerHTML = '<div class="loading-box"><div class="spinner"></div><p>Generating 10 format + angle combinations for "'+esc(WS[n].topic||'')+'"...</p></div>';
  try {
    const r = await fetch('/api/base-ideas',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({topic:WS[n].topic, competitor_videos:WS[n].competitorVideos||[],
        formats:WS[n].formats||[], angles:WS[n].angles||[]})});
    const d = await r.json();
    if(d.error){grid.innerHTML='<p style="color:#c0392b">Error: '+esc(d.error)+'</p>'; return;}
    WS[n].baseIdeas = (d.ideas||[]).map(i=>({...i, locked:false}));
    renderBaseIdeas(n);
    saveSession(n);
  } catch(e){grid.innerHTML='<p style="color:#c0392b">Error: '+esc(e.message)+'</p>';}
}

const MIN_LOCKED_TO_PROCEED = 5;

function renderBaseIdeas(n) {
  const ideas = WS[n].baseIdeas||[];
  const grid = document.getElementById('bi-grid-'+n);
  grid.innerHTML = '';
  ideas.forEach((idea,i)=>{
    const slot = document.createElement('div');
    slot.className = 'bi-slot'+(idea.locked?' bi-locked':'');
    slot.id = 'bi-slot-'+n+'-'+i;

    const top = document.createElement('div');
    top.className = 'bi-slot-top';

    const num = document.createElement('span');
    num.className = 'bi-slot-num';
    num.textContent = i+1;

    const lockBtn = document.createElement('button');
    lockBtn.className = 'bi-lock-btn';
    lockBtn.textContent = idea.locked ? '🔒 Locked' : '🔓 Lock';
    lockBtn.title = idea.locked ? 'Unlock' : 'Lock';
    lockBtn.onclick = () => toggleLock(n, i);

    top.appendChild(num);
    top.appendChild(lockBtn);
    slot.appendChild(top);

    if(WS[n].editIdx === i){
      slot.appendChild(mkIdeaEditor(n, i, idea));
    } else {
      const headline = document.createElement('div');
      headline.className = 'bi-headline';
      headline.textContent = idea.headline || idea.angle || '';
      headline.title = 'Click to edit this idea';
      headline.onclick = () => startEditIdea(n, i);
      slot.appendChild(headline);

      const hint = document.createElement('div');
      hint.className = 'bi-edit-hint';
      hint.textContent = '✎ click to write your own / tweak';
      slot.appendChild(hint);

      const metaRow = document.createElement('div');
      metaRow.className = 'bi-meta-row';
      const fmtDef = FORMAT_PALETTE.find(f=>f.key===idea.format);
      const fmtBadge = document.createElement('span');
      fmtBadge.className = 'bi-slot-badge';
      fmtBadge.textContent = (fmtDef ? fmtDef.label : idea.format || '').toLowerCase();
      metaRow.appendChild(fmtBadge);
      if(idea.angle){
        const angleBadge = document.createElement('span');
        angleBadge.className = 'bi-angle-view';
        angleBadge.textContent = idea.angle;
        metaRow.appendChild(angleBadge);
      }
      slot.appendChild(metaRow);

      const desc = document.createElement('div');
      desc.className = 'bi-desc';
      desc.textContent = idea.description||'';
      slot.appendChild(desc);
    }

    grid.appendChild(slot);
  });
  const lockedCount = ideas.filter(idea=>idea.locked).length;
  const btn = document.getElementById('bi-verify-btn-'+n);
  btn.disabled = lockedCount < Math.min(MIN_LOCKED_TO_PROCEED, ideas.length || MIN_LOCKED_TO_PROCEED);
  btn.textContent = lockedCount >= ideas.length && ideas.length>0
    ? 'Run verify checks →'
    : 'Run verify checks ('+lockedCount+' locked, need '+MIN_LOCKED_TO_PROCEED+'+) →';
}

// Editable view of a card: headline becomes a text box; format + angle become
// reconfirmable controls (dropdown / clickable tags) instead of always-on inputs
// that silently update state with no visible effect. Reconfirming is optional -
// leave them untouched and the original values are kept on Save.
function mkIdeaEditor(n, i, idea) {
  const wrap = document.createElement('div');

  const ta = document.createElement('textarea');
  ta.className = 'bi-headline-edit';
  ta.rows = 2;
  ta.value = idea.headline || idea.angle || '';
  ta.placeholder = 'Write your own idea...';
  wrap.appendChild(ta);

  const fmtRow = document.createElement('div');
  fmtRow.className = 'bi-format-row';
  fmtRow.style.marginTop = '8px';
  const sel = document.createElement('select');
  sel.className = 'bi-format-sel';
  FORMAT_PALETTE.forEach(f=>{
    const opt = document.createElement('option');
    opt.value = f.key; opt.textContent = f.label.toLowerCase();
    if(f.key===idea.format) opt.selected = true;
    sel.appendChild(opt);
  });
  fmtRow.appendChild(sel);
  wrap.appendChild(fmtRow);

  const angleLbl = document.createElement('div');
  angleLbl.className = 'bi-edit-hint';
  angleLbl.style.margin = '8px 0 4px';
  angleLbl.textContent = 'Angle (click to add, or leave as-is):';
  wrap.appendChild(angleLbl);

  const angleInp = document.createElement('input');
  angleInp.className = 'bi-angle-inp';
  angleInp.type = 'text';
  angleInp.value = idea.angle||'';
  angleInp.placeholder = 'angle...';
  wrap.appendChild(angleInp);

  const chipRow = document.createElement('div');
  chipRow.className = 'bi-chip-row';
  ANGLE_PALETTE.forEach(a=>{
    const chip = document.createElement('span');
    chip.className = 'bi-chip';
    chip.textContent = a.label;
    chip.onclick = () => {
      const cur = angleInp.value.split(',').map(s=>s.trim()).filter(Boolean);
      const has = cur.includes(a.label);
      const next = has ? cur.filter(x=>x!==a.label) : [...cur, a.label];
      angleInp.value = next.join(', ');
      chip.classList.toggle('on', !has);
    };
    if((idea.angle||'').includes(a.label)) chip.classList.add('on');
    chipRow.appendChild(chip);
  });
  wrap.appendChild(chipRow);

  const actions = document.createElement('div');
  actions.className = 'bi-edit-actions';
  actions.style.marginTop = '10px';
  const saveBtn = document.createElement('button');
  saveBtn.className = 'bi-edit-save';
  saveBtn.textContent = 'Save';
  saveBtn.onclick = () => {
    updateSlot(n, i, 'headline', ta.value.trim());
    updateSlot(n, i, 'format', sel.value);
    updateSlot(n, i, 'angle', angleInp.value.trim());
    WS[n].editIdx = null;
    renderBaseIdeas(n);
  };
  const cancelBtn = document.createElement('button');
  cancelBtn.className = 'bi-edit-cancel';
  cancelBtn.textContent = 'Cancel';
  cancelBtn.onclick = () => { WS[n].editIdx = null; renderBaseIdeas(n); };
  actions.appendChild(saveBtn);
  actions.appendChild(cancelBtn);
  wrap.appendChild(actions);

  return wrap;
}

function startEditIdea(n, i) {
  WS[n].editIdx = i;
  renderBaseIdeas(n);
}

function toggleLock(n, idx) {
  if(!WS[n].baseIdeas) return;
  WS[n].baseIdeas[idx].locked = !WS[n].baseIdeas[idx].locked;
  renderBaseIdeas(n);
  saveSession(n);
}

function updateSlot(n, idx, field, value) {
  if(!WS[n].baseIdeas) return;
  WS[n].baseIdeas[idx][field] = value;
  saveSession(n);
}

async function regenerateUnlocked(n) {
  const ideas = WS[n].baseIdeas||[];
  const lockedIdeas = ideas.map(i=>i.locked ? [i.format, i.angle] : null);
  const unlockedCount = lockedIdeas.filter(x=>x===null).length;
  if(unlockedCount===0){ alert('All slots are locked. Unlock some to regenerate them.'); return; }
  const grid = document.getElementById('bi-grid-'+n);
  // Dim unlocked slots
  ideas.forEach((_,i)=>{
    const slot = document.getElementById('bi-slot-'+n+'-'+i);
    if(slot && !ideas[i].locked) slot.style.opacity='0.4';
  });
  document.getElementById('bi-regen-btn-'+n).disabled = true;
  try {
    const r = await fetch('/api/base-ideas/regenerate',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({topic:WS[n].topic, competitor_videos:WS[n].competitorVideos||[], locked_ideas:lockedIdeas,
        formats:WS[n].formats||[], angles:WS[n].angles||[]})});
    const d = await r.json();
    if(d.error){alert('Error: '+esc(d.error)); return;}
    // Keep locked slots exactly as they were (preserves headline + edits); replace unlocked.
    WS[n].baseIdeas = (d.ideas||[]).map((idea,i)=> (ideas[i] && ideas[i].locked) ? ideas[i] : {...idea, locked:false});
    renderBaseIdeas(n);
    saveSession(n);
  } catch(e){alert('Error: '+e.message);}
  finally { document.getElementById('bi-regen-btn-'+n).disabled = false; }
}

function enterVerify(n) {
  ph(n,'verify');
  const ideas = (WS[n].baseIdeas||[]).filter(i=>i.locked);
  WS[n].verifyState = ideas.map(()=>({decision:null}));
  renderVerify(n, ideas);
}

const VERIFY_CHECKS = [
  {key:'feasible', label:'Feasibility', q:'Can I actually execute this video?'},
  {key:'stranger', label:'Stranger test', q:'Would someone with no idea who I am still be interested?'},
  {key:'audience', label:'Audience test', q:'Will this be interesting to at least 80% of my existing audience?'},
  {key:'brand', label:'Brand alignment', q:'Does this fit the brand I am building?'},
  {key:'title', label:'Title + thumbnail', q:'Does this idea have a clickable title and thumbnail inside it?'}
];

function renderVerify(n, ideas) {
  const cont = document.getElementById('verify-cont-'+n);
  cont.innerHTML = '';

  // The 5 checks defined once at the top. Judge each idea against these, then keep or cut.
  const legend = document.createElement('div');
  legend.className = 'verify-legend';
  legend.innerHTML = '<div class="verify-legend-hd">Judge each idea against these five. Keep the ones that pass them all, cut the rest.</div>'
    + VERIFY_CHECKS.map(c=>'<div class="verify-legend-row"><b>'+esc(c.label)+'</b><span>'+esc(c.q)+'</span></div>').join('');
  cont.appendChild(legend);

  ideas.forEach((idea, ii)=>{
    const st = WS[n].verifyState[ii];
    const card = document.createElement('div');
    card.className = 'verify-card'+(st.decision==='keep'?' verify-keep':st.decision==='cut'?' verify-cut':'');
    card.id = 'verify-card-'+n+'-'+ii;

    const hd = document.createElement('div');
    hd.className = 'verify-card-hd';

    const main = document.createElement('div');
    main.className = 'verify-hd-main';

    // Title = the video headline, with a hover tooltip showing the in-depth notes.
    const titleWrap = document.createElement('div');
    titleWrap.className = 'verify-title';
    titleWrap.appendChild(document.createTextNode(idea.headline || idea.angle || 'Untitled idea'));
    if(idea.description){
      const tipIcon = document.createElement('span');
      tipIcon.className = 'verify-tip-icon';
      tipIcon.textContent = 'ⓘ';
      titleWrap.appendChild(tipIcon);
      const tip = document.createElement('div');
      tip.className = 'verify-tip';
      tip.textContent = idea.description;
      titleWrap.appendChild(tip);
    }
    main.appendChild(titleWrap);

    const meta = document.createElement('div');
    meta.className = 'verify-meta';
    const badge = document.createElement('span');
    badge.className = 'bi-slot-badge';
    badge.textContent = idea.format;
    meta.appendChild(badge);
    if(idea.angle) meta.appendChild(document.createTextNode(' '+idea.angle));
    main.appendChild(meta);

    // Keep / Cut decision (the one decision per idea)
    const dec = document.createElement('div');
    dec.className = 'verify-decide';
    const keepBtn = document.createElement('button');
    keepBtn.id = 'verify-keep-'+n+'-'+ii;
    keepBtn.className = 'vd-btn vd-keep'+(st.decision==='keep'?' on':'');
    keepBtn.textContent = 'Keep';
    keepBtn.onclick = () => setDecision(n, ii, 'keep');
    const cutBtn = document.createElement('button');
    cutBtn.id = 'verify-cut-'+n+'-'+ii;
    cutBtn.className = 'vd-btn vd-cut'+(st.decision==='cut'?' on':'');
    cutBtn.textContent = 'Cut';
    cutBtn.onclick = () => setDecision(n, ii, 'cut');
    dec.appendChild(keepBtn);
    dec.appendChild(cutBtn);

    hd.appendChild(main);
    hd.appendChild(dec);
    card.appendChild(hd);

    cont.appendChild(card);
  });
  updateAddBtn(n);
}

function setDecision(n, ii, decision) {
  if(!WS[n].verifyState) return;
  const st = WS[n].verifyState[ii];
  st.decision = (st.decision===decision) ? null : decision; // click again to undo
  const card = document.getElementById('verify-card-'+n+'-'+ii);
  if(card) card.className = 'verify-card'+(st.decision==='keep'?' verify-keep':st.decision==='cut'?' verify-cut':'');
  const keepBtn = document.getElementById('verify-keep-'+n+'-'+ii);
  const cutBtn = document.getElementById('verify-cut-'+n+'-'+ii);
  if(keepBtn) keepBtn.className = 'vd-btn vd-keep'+(st.decision==='keep'?' on':'');
  if(cutBtn) cutBtn.className = 'vd-btn vd-cut'+(st.decision==='cut'?' on':'');
  updateAddBtn(n);
}

function updateAddBtn(n) {
  const states = WS[n].verifyState||[];
  const keepCount = states.filter(s=>s.decision==='keep').length;
  const btn = document.getElementById('verify-add-btn-'+n);
  if(btn){
    btn.disabled = keepCount === 0;
    btn.textContent = keepCount > 0
      ? 'Add '+keepCount+' kept idea'+(keepCount!==1?'s':'')+' to backlog'
      : 'Mark ideas to keep';
  }
}

async function addToBacklog(n) {
  const ideas = (WS[n].baseIdeas||[]).filter(i=>i.locked);
  const states = WS[n].verifyState||[];
  const keep = ideas.filter((_,i)=> states[i] && states[i].decision==='keep');
  if(!keep.length) return;
  const btn = document.getElementById('verify-add-btn-'+n);
  btn.disabled = true;
  btn.textContent = 'Adding...';
  let added = 0;
  for(const idea of keep){
    try {
      await fetch('/api/backlog/add',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({topic:WS[n].topic||WS[n].title, format:idea.format, angle:idea.angle,
          headline:idea.headline||'', description:idea.description||'', view_goal:WS[n].viewGoal||0, source_id:WS[n].sourceId})});
      added++;
    } catch(e){ console.error('Backlog add error',e); }
  }
  btn.textContent = added+' idea'+(added!==1?'s':'')+' added to backlog!';
  await loadBacklog();
  // Auto-advance to the backlog (the next step) so kept ideas are right there.
  setTimeout(() => switchTab('backlog'), 650);
}

// ── develop flow (from backlog → thumbnail → script) ─────────────────────────

async function developIdea(ideaId, topic) {
  const n = 'b'+ideaId;
  const id = 'w'+n;
  if(document.getElementById('panel-'+id)){switchTab(id);return;}
  const idea = (window.BACKLOG_IDEAS||{})[ideaId] || {};
  WS[n] = {concept:null, types:['tutorial'], title:topic, sourceId:ideaId, mode:'develop', ideaCtx:idea};
  _openTab(id, topic, mkWorkshopHTML(n, topic, ''));
  _setupWorkshopHandlers(n);
  // If script work already exists, resume straight there instead of forcing a click
  // back through the thumbnail phase every time you reopen an idea.
  let rec = {};
  try { rec = await (await fetch('/api/dev-workspace/'+n)).json(); } catch(e) { rec = {}; }
  if(rec.intro_locked || rec.intro || rec.outline || rec.intro_visuals){
    enterScript(n);
  } else {
    // Straight to the thumbnail. The content-gap research (transcripts/comments) feeds the
    // SCRIPT, not the thumbnail, so it runs later in the script step, not here.
    enterThumbnail(n);
  }
}

// Explore an archived item the same way (Archive tab "Explore" button). Mirrors
// developIdea but keyed 'a<id>' - the server resolves it via ArchiveStore's snapshot.
async function developArchived(itemId, label) {
  const n = 'a'+itemId;
  const id = 'w'+n;
  if(document.getElementById('panel-'+id)){switchTab(id);return;}
  WS[n] = {concept:null, types:['tutorial'], title:label, sourceId:itemId, mode:'develop', ideaCtx:{}};
  _openTab(id, label, mkWorkshopHTML(n, label, ''));
  _setupWorkshopHandlers(n);
  enterThumbnail(n);
}
const _study_cache_js = {};

async function startStudy(n) {
  ph(n,'loading');
  try {
    const types = encodeURIComponent((WS[n].types||[]).join(','));
    const r = await fetch('/api/study/'+n+'?types='+types);
    const d = await r.json();
    if (d.error) { document.getElementById('ph-loading-'+n).innerHTML='<p style="color:#c0392b">Error: '+d.error+'</p>'; return; }
    renderConceptCards(n, d.concepts||[]);
    ph(n,'concepts');
  } catch(e) {
    document.getElementById('ph-loading-'+n).innerHTML='<p style="color:#c0392b">Error: '+e.message+'</p>';
  }
}

function renderConceptCards(n, concepts) {
  const grid = document.getElementById('cg-'+n);
  concepts.forEach(c => {
    const card = document.createElement('div');
    card.className = 'pick-card';
    const t = c.type||'';
    const tc = TYPE_COLORS[t.toLowerCase()]||'#7a8a99';
    const badge = t ? '<span class="type-badge" style="background:'+tc+'">'+esc(t)+'</span>' : '';
    const edge = c.edge ? '<div class="pc-edge"><span class="pc-edge-lbl">Beats the rest by</span> '+esc(c.edge)+'</div>' : '';
    card.innerHTML = badge+'<div class="pc-title">'+esc(c.title)+'</div><div class="pc-angle">'+esc(c.angle)+'</div>'+edge;
    card.onclick = () => pickConcept(n, c);
    grid.appendChild(card);
  });
}

function pickConcept(n, concept) {
  WS[n].concept = concept;
  const t = concept.type||'';
  const tc = TYPE_COLORS[t.toLowerCase()]||'#7a8a99';
  const badge = t ? '<span class="type-badge" style="background:'+tc+'">'+esc(t)+'</span>' : '';
  const tag = concept.broad ? '<span class="broad-tag">whole topic</span>'
            : concept.custom ? '<span class="own-tag">your idea</span>' : '';
  const showAngle = concept.angle && concept.angle !== concept.title;
  document.getElementById('sel-'+n).innerHTML =
    '<div class="sel-strip">'
    +'<div class="sel-strip-top">'+badge+tag
    +'<span class="sel-strip-title">'+esc(concept.title)+'</span>'
    +'<span class="change-link" onclick="changeConcept(\\''+n+'\\')">Change</span>'
    +'</div>'
    +(showAngle ? '<div class="sel-strip-angle">'+esc(concept.angle)+'</div>' : '')
    +'</div>';
  document.getElementById('sel-'+n).style.display='block';
  document.getElementById('orig-'+n).style.display='none';
  document.querySelector('#panel-w'+n+' .or-sep').style.display='none';
  document.getElementById('cg-'+n).style.display='none';
  document.getElementById('custom-'+n).style.display='none';
  document.getElementById('write2-'+n).style.display='flex';
}

function changeConcept(n) {
  WS[n].concept=null;
  document.getElementById('orig-'+n).style.display='';
  document.querySelector('#panel-w'+n+' .or-sep').style.display='';
  document.getElementById('cg-'+n).style.display='';
  document.getElementById('custom-'+n).style.display='';
  document.getElementById('sel-'+n).style.display='none';
  document.getElementById('write2-'+n).style.display='none';
}

function useOriginal(n) {
  const types=WS[n].types||['tutorial'];
  pickConcept(n, {title:WS[n].title, type:types[0]||'', angle:'', edge:'', rationale:'', broad:true});
}

function useOwnIdea(n) {
  const ta=document.getElementById('own-'+n);
  const text=(ta.value||'').trim();
  if(!text){ ta.focus(); return; }
  const types=WS[n].types||['tutorial'];
  pickConcept(n, {title:text, type:types[0]||'', angle:text, edge:'', rationale:'', custom:true});
}

async function writeBrief(n) {
  ph(n,'building');
  const w=WS[n];
  try {
    const r = await fetch('/api/make', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({n, concept:w.concept})
    });
    const d = await r.json();
    if(d.error){alert('Error: '+d.error); ph(n,'thumbnail'); return;}
    document.getElementById('brief-content-'+n).innerHTML=d.html;
    ph(n,'brief');
  } catch(e){alert('Error: '+e.message); ph(n,'thumbnail');}
}

async function enterThumbnail(n) {
  ph(n,'thumbnail');
  renderIdeaContext(n);
  await loadDevWorkspace(n);       // load first, so the saved suggestion is available
  loadThumbnailSuggestion(n);
}

// Go back to the thumbnail page from the script page WITHOUT touching the AI suggestion.
// enterThumbnail calls loadThumbnailSuggestion, which GENERATES (two LLM calls, real cost)
// whenever nothing is saved yet. That is pure waste once the thumbnail is already made.
// This still runs loadDevWorkspace, so the gallery renders and upload stays bound.
async function backToThumbnail(n) {
  ph(n,'thumbnail');
  renderIdeaContext(n);
  await loadDevWorkspace(n);
}

// The one AI-generated part of the (otherwise static-reference) thumbnail page:
// a recommended gap type + 3 main-character options for THIS specific idea.
// SAVED once generated (persisted as thumbnail_suggestion) so reopening the idea
// restores it instead of re-running the LLM (which cost credits + changed every time).
// Regenerate only on explicit request.
async function loadThumbnailSuggestion(n) {
  const box = document.getElementById('tw-suggest-'+n);
  if(!box) return;
  if(_tw(n).suggestion){ renderThumbnailSuggestion(n, _tw(n).suggestion); return; }
  const rec = WS[n].devWorkspace || {};
  const saved = rec.thumbnail_suggestion;
  if(saved && (saved.gap_type || (saved.main_characters||[]).length)){
    _tw(n).suggestion = saved;
    renderThumbnailSuggestion(n, saved);
    return;
  }
  // Never spend credits suggesting a thumbnail direction for an idea whose thumbnail is
  // already made. Uploaded or chosen artwork means that decision is behind us.
  if((rec.thumbnails||[]).length || rec.chosen_thumbnail_filename){
    box.style.display = 'none';
    return;
  }
  await _generateThumbnailSuggestion(n);
}

async function _generateThumbnailSuggestion(n) {
  const box = document.getElementById('tw-suggest-'+n);
  if(!box) return;
  box.style.display = 'block';
  box.innerHTML = '<div class="tw-suggest-loading"><div class="spinner" style="width:14px;height:14px;border-width:2px;margin:0"></div> Working out the gap type and main character for this idea&hellip;</div>';
  try {
    const gapR = await fetch('/api/thumbnail-workshop/'+n+'/gap', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({})});
    const gap = await gapR.json();
    if(gap.error){ box.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(gap.error)+'</p>'; return; }
    let mainChars = [];
    if(gap.gap_type && gap.gap_question){
      const desR = await fetch('/api/thumbnail-workshop/'+n+'/design', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({gap_type:gap.gap_type, gap_question:gap.gap_question})});
      const des = await desR.json();
      if(Array.isArray(des.main_character)) mainChars = des.main_character.filter(Boolean).slice(0,3);
    }
    const suggestion = {gap_type:gap.gap_type, gap_question:gap.gap_question, rationale:gap.rationale, main_characters:mainChars};
    _tw(n).suggestion = suggestion;
    saveDevField(n, 'thumbnail_suggestion', suggestion);   // persist so it does not regenerate on reopen
    renderThumbnailSuggestion(n, suggestion);
  } catch(e){ box.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(e.message)+'</p>'; }
}

function regenerateThumbnailSuggestion(n) {
  _tw(n).suggestion = null;
  _generateThumbnailSuggestion(n);
}

function renderThumbnailSuggestion(n, s) {
  const box = document.getElementById('tw-suggest-'+n);
  if(!box) return;
  box.style.display = 'block';
  box.innerHTML = '<div class="tw-suggest-hd">AI reference only - not a decision. <a href="#" id="tw-suggest-regen-'+n+'" class="tw-suggest-regen">Regenerate</a> &middot; confirm your own direction below.</div>'
    + (s.gap_type ? '<div class="tw-suggest-row"><span class="tw-suggest-lbl">Gap type</span><span class="tw-suggest-gap">'+esc(s.gap_type)+'</span></div>' : '')
    + (s.rationale ? '<div class="tw-suggest-why">'+esc(s.rationale)+'</div>' : '')
    + (s.gap_question ? '<div class="tw-suggest-row"><span class="tw-suggest-lbl">Question it should raise</span>'+esc(s.gap_question)+'</div>' : '')
    + (s.main_characters && s.main_characters.length ? '<div class="tw-suggest-row"><span class="tw-suggest-lbl">Main character - 3 options</span></div><ul class="tw-suggest-mc">'
        + s.main_characters.map(m=>'<li>'+esc(m)+'</li>').join('') + '</ul>' : '');
  const rb = document.getElementById('tw-suggest-regen-'+n);
  if(rb) rb.onclick = (e) => { e.preventDefault(); regenerateThumbnailSuggestion(n); };
}

// ── dev workspace: thumbnail notes + stored thumbnails + intro + outline ──────
// A per-idea "database" so everything built for this video (built externally in
// Higgsfield/Canva, then uploaded here) lives in one place. Not wired to Notion.

async function loadDevWorkspace(n) {
  try {
    const r = await fetch('/api/dev-workspace/'+n);
    const rec = await r.json();
    WS[n].devWorkspace = rec;
    const notesEl = document.getElementById('tw-notes-'+n);
    if(notesEl && rec.thumbnail_notes && !notesEl.value) notesEl.value = rec.thumbnail_notes;
    bindAutosave(n, notesEl, 'thumbnail_notes');

    const gapTypeEl = document.getElementById('confirmed-gap-type-'+n);
    if(gapTypeEl){
      if(rec.confirmed_gap_type) gapTypeEl.value = rec.confirmed_gap_type;
      gapTypeEl.onchange = () => saveDevField(n, 'confirmed_gap_type', gapTypeEl.value);
    }
    const mainCharEl = document.getElementById('confirmed-main-char-'+n);
    if(mainCharEl){
      if(rec.confirmed_main_character && !mainCharEl.value) mainCharEl.value = rec.confirmed_main_character;
      bindAutosave(n, mainCharEl, 'confirmed_main_character');
    }

    renderThumbGallery(n, rec.thumbnails||[]);
    const uploadBtn = document.getElementById('thumb-upload-btn-'+n);
    const uploadInput = document.getElementById('thumb-upload-input-'+n);
    if(uploadBtn && uploadInput){
      uploadBtn.onclick = () => uploadInput.click();
      uploadInput.onchange = () => uploadThumbnails(n);
    }
  } catch(e){ console.error('loadDevWorkspace failed', e); }
}

function saveDevField(n, field, value) {
  saveDevFields(n, {[field]: value});
}

function saveDevFields(n, obj) {
  if(WS[n].devWorkspace) Object.assign(WS[n].devWorkspace, obj);
  fetch('/api/dev-workspace/'+n+'/save', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(obj)}).catch(e => console.error('save failed', e));
}

// Autosave a field/textarea so nothing depends on the blur event firing: saves as you
// type (debounced) AND on blur (immediate). The user's decisions must never be lost just
// because they closed the tab without clicking away first.
const _devSaveTimers = {};
function bindAutosave(n, el, field) {
  if(!el) return;
  bindAutosaveFn(el, n+'|'+field, () => saveDevField(n, field, el.value));
}
// Debounced save-on-input + immediate save-on-blur for any custom save function.
function bindAutosaveFn(el, key, fn) {
  if(!el) return;
  el.oninput = () => { clearTimeout(_devSaveTimers[key]); _devSaveTimers[key] = setTimeout(fn, 500); };
  el.onblur = fn;
}

function renderThumbGallery(n, thumbnails) {
  const grid = document.getElementById('thumb-gallery-'+n);
  if(!grid) return;
  const chosen = (WS[n].devWorkspace||{}).chosen_thumbnail_filename || '';
  grid.innerHTML = '';
  thumbnails.forEach(t => {
    const item = document.createElement('div');
    item.className = 'thumb-gallery-item'+(t.filename===chosen ? ' thumb-gallery-final':'');
    const img = document.createElement('img');
    img.className = 'thumb-gallery-img';
    img.src = t.url; img.loading = 'lazy'; img.alt = 'stored thumbnail';
    const finalBtn = document.createElement('button');
    finalBtn.className = 'thumb-gallery-final-btn';
    finalBtn.textContent = t.filename===chosen ? '★ Final' : '☆ Mark final';
    finalBtn.onclick = () => setChosenThumbnail(n, t.filename===chosen ? '' : t.filename);
    const del = document.createElement('button');
    del.className = 'thumb-gallery-del'; del.title = 'Delete'; del.textContent = '×';
    del.onclick = () => deleteThumbnail(n, t.filename);
    item.appendChild(img); item.appendChild(finalBtn); item.appendChild(del);
    grid.appendChild(item);
  });
}

function setChosenThumbnail(n, filename) {
  saveDevField(n, 'chosen_thumbnail_filename', filename);
  renderThumbGallery(n, (WS[n].devWorkspace||{}).thumbnails||[]);
}

async function uploadThumbnails(n) {
  const input = document.getElementById('thumb-upload-input-'+n);
  const status = document.getElementById('thumb-upload-status-'+n);
  if(!input.files || !input.files.length) return;
  const fd = new FormData();
  for(const f of input.files) fd.append('files', f);
  status.textContent = 'Uploading…';
  try {
    const r = await fetch('/api/thumbnail-uploads/'+n, {method:'POST', body: fd});
    const d = await r.json();
    if(d.error){ status.textContent = d.error; return; }
    if(WS[n].devWorkspace) WS[n].devWorkspace.thumbnails = d.thumbnails||[];
    renderThumbGallery(n, d.thumbnails||[]);
    status.textContent = '';
  } catch(e){ status.textContent = 'Upload failed: '+e.message; }
  finally { input.value = ''; }
}

async function deleteThumbnail(n, filename) {
  try {
    const r = await fetch('/api/thumbnail-uploads/'+n+'/delete', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({filename})});
    const d = await r.json();
    if(WS[n].devWorkspace) WS[n].devWorkspace.thumbnails = d.thumbnails||[];
    renderThumbGallery(n, d.thumbnails||[]);
  } catch(e){ console.error('delete failed', e); }
}

// ── script workshop: intro, then outline ──────────────────────────────────────

// Script flow: your notes (4 boxes) -> flowing intro -> lock -> visuals -> lock -> outline.
async function enterScript(n) {
  ph(n,'script');
  renderIdeaContext(n, 'script-idea-ctx-'+n);
  let rec = WS[n].devWorkspace;
  if(!rec){
    try { rec = await (await fetch('/api/dev-workspace/'+n)).json(); WS[n].devWorkspace = rec; }
    catch(e){ rec = {}; }
  }

  // Bind the buttons (bound by id, no inline handlers).
  const bind = (id, fn) => { const el = document.getElementById(id); if(el) el.onclick = fn; };
  bind('intro-write-btn-'+n, () => generateIntro(n));
  bind('intro-regen-btn-'+n, () => generateIntro(n));
  bind('intro-lock-btn-'+n, () => lockIntro(n));
  bind('visuals-regen-btn-'+n, () => generateVisuals(n));
  bind('visuals-lock-btn-'+n, () => lockVisuals(n));
  bind('organize-research-btn-'+n, () => organizeResearch(n));
  bind('write-script-btn-'+n, () => writeScript(n));
  bind('outline-regen-btn-'+n, () => writeScript(n));

  // Restore the 4 note boxes.
  const setBox = (id, val) => { const el = document.getElementById(id); if(el){ el.value = val||''; bindAutosaveFn(el, id, () => saveIntroNotes(n)); } };
  setBox('intro-in-hook-'+n, rec.intro_input_hook);
  setBox('intro-in-gap-'+n, rec.intro_input_gap);
  setBox('intro-in-context-'+n, rec.intro_input_context);
  setBox('intro-in-bias-'+n, rec.intro_input_bias);

  // Restore the raw-research box (own autosave field, feeds the organise step).
  const researchEl = document.getElementById('research-raw-'+n);
  if(researchEl){ researchEl.value = rec.script_research_raw || ''; bindAutosave(n, researchEl, 'script_research_raw'); }

  // Restore the ideas box (own autosave field, not part of the batched intro notes).
  const ideasEl = document.getElementById('ideas-text-'+n);
  if(ideasEl){ ideasEl.value = rec.script_ideas || ''; bindAutosave(n, ideasEl, 'script_ideas'); }

  // Restore whatever stage we were at.
  if(rec.intro){
    document.getElementById('intro-out-section-'+n).style.display = '';
    showIntro(n, {intro_script:rec.intro, rationale:rec.intro_rationale||''});
  }
  if(rec.intro_locked){
    document.getElementById('visuals-section-'+n).style.display = '';
    if(rec.intro_visuals) showVisuals(n, {visuals:rec.intro_visuals, rationale:rec.intro_visuals_rationale||''});
  }
  if(rec.intro_visuals_locked){
    document.getElementById('ideas-section-'+n).style.display = '';
  }
  if(rec.outline){
    document.getElementById('outline-section-'+n).style.display = '';
    showOutline(n, {outline:rec.outline, rationale:rec.outline_rationale||''});
  }
}

function _introInputs(n) {
  const v = id => (document.getElementById(id)||{}).value || '';
  return {
    hook: v('intro-in-hook-'+n),
    gap: v('intro-in-gap-'+n),
    context: v('intro-in-context-'+n),
    input_bias: v('intro-in-bias-'+n),
  };
}

function saveIntroNotes(n) {
  const i = _introInputs(n);
  saveDevFields(n, {
    intro_input_hook: i.hook, intro_input_gap: i.gap,
    intro_input_context: i.context, intro_input_bias: i.input_bias,
  });
}

// Confirmed thumbnail direction (used only for the VISUALS step - first shot matches it).
function _thumbnailCtxFor(n) {
  const rec = WS[n].devWorkspace || {};
  const gapTypeEl = document.getElementById('confirmed-gap-type-'+n);
  const mainCharEl = document.getElementById('confirmed-main-char-'+n);
  const notesEl = document.getElementById('tw-notes-'+n);
  const chosen = rec.chosen_thumbnail_filename || '';
  return {
    gap_type: (gapTypeEl ? gapTypeEl.value : rec.confirmed_gap_type) || '',
    main_character: (mainCharEl ? mainCharEl.value : rec.confirmed_main_character) || '',
    notes: (notesEl ? notesEl.value : rec.thumbnail_notes || '')
      + (chosen ? '\\n(A final thumbnail image has been chosen and uploaded - build on the notes/main character above, which describe it.)' : '')
  };
}

async function generateIntro(n) {
  document.getElementById('intro-out-section-'+n).style.display = '';
  const loading = document.getElementById('intro-loading-'+n);
  const content = document.getElementById('intro-content-'+n);
  const writeBtn = document.getElementById('intro-write-btn-'+n);
  const regenBtn = document.getElementById('intro-regen-btn-'+n);
  loading.style.display = ''; content.style.display = 'none';
  if(writeBtn) writeBtn.disabled = true;
  if(regenBtn) regenBtn.disabled = true;
  saveIntroNotes(n);
  try {
    const r = await fetch('/api/script/'+n+'/intro', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({inputs: _introInputs(n)})});
    const d = await r.json();
    if(d.error){ loading.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(d.error)+'</p>'; return; }
    showIntro(n, d);
  } catch(e){ loading.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(e.message)+'</p>'; }
  finally { if(writeBtn){ writeBtn.disabled = false; writeBtn.textContent = 'Rewrite my intro'; } if(regenBtn) regenBtn.disabled = false; }
}

function showIntro(n, d) {
  const loading = document.getElementById('intro-loading-'+n);
  const content = document.getElementById('intro-content-'+n);
  loading.style.display = 'none'; content.style.display = '';
  const rat = document.getElementById('intro-rationale-'+n);
  if(rat) rat.textContent = d.rationale || '';
  const textEl = document.getElementById('intro-text-'+n);
  textEl.value = d.intro_script || '';
  bindAutosave(n, textEl, 'intro');
  const regenBtn = document.getElementById('intro-regen-btn-'+n);
  if(regenBtn) regenBtn.style.display = '';
  const writeBtn = document.getElementById('intro-write-btn-'+n);
  if(writeBtn) writeBtn.textContent = 'Rewrite my intro';
}

async function lockIntro(n) {
  const finalIntro = (document.getElementById('intro-text-'+n)||{}).value || '';
  saveDevField(n, 'intro', finalIntro);
  saveDevField(n, 'intro_locked', true);
  // Log this finalised intro to the style corpus (raw material for future learning;
  // nothing reads it yet). Fire-and-forget - never blocks the lock flow.
  fetch('/api/script/'+n+'/log-intro', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({final_intro: finalIntro})}).catch(()=>{});
  document.getElementById('visuals-section-'+n).style.display = '';
  const rec = WS[n].devWorkspace || {};
  if(!rec.intro_visuals){ generateVisuals(n); }
  document.getElementById('script-columns-'+n).scrollIntoView({behavior:'smooth', block:'start'});
}

async function generateVisuals(n) {
  const loading = document.getElementById('visuals-loading-'+n);
  const content = document.getElementById('visuals-content-'+n);
  const regenBtn = document.getElementById('visuals-regen-btn-'+n);
  loading.style.display = ''; content.style.display = 'none';
  if(regenBtn) regenBtn.disabled = true;
  const introText = (document.getElementById('intro-text-'+n)||{}).value || '';
  try {
    const r = await fetch('/api/script/'+n+'/visuals', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({intro_script: introText, thumbnail_ctx: _thumbnailCtxFor(n)})});
    const d = await r.json();
    if(d.error){ loading.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(d.error)+'</p>'; return; }
    showVisuals(n, d);
  } catch(e){ loading.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(e.message)+'</p>'; }
  finally { if(regenBtn) regenBtn.disabled = false; }
}

function showVisuals(n, d) {
  const loading = document.getElementById('visuals-loading-'+n);
  const content = document.getElementById('visuals-content-'+n);
  loading.style.display = 'none'; content.style.display = '';
  const rat = document.getElementById('visuals-rationale-'+n);
  if(rat) rat.textContent = d.rationale || '';
  const textEl = document.getElementById('visuals-text-'+n);
  textEl.value = d.visuals || '';
  bindAutosave(n, textEl, 'intro_visuals');
  const regenBtn = document.getElementById('visuals-regen-btn-'+n);
  if(regenBtn) regenBtn.style.display = '';
}

async function lockVisuals(n) {
  saveDevField(n, 'intro_visuals', (document.getElementById('visuals-text-'+n)||{}).value || '');
  saveDevField(n, 'intro_visuals_locked', true);
  document.getElementById('ideas-section-'+n).style.display = '';
  document.getElementById('ideas-section-'+n).scrollIntoView({behavior:'smooth', block:'start'});
}

// Organise raw pasted research (e.g. from Perplexity) into Setup/Progress/Payoff notes,
// with every non-obvious term defined - replaces the manual ChatGPT round-trip. Result
// lands in the ideas box below, fully editable before scripting.
async function organizeResearch(n) {
  const researchText = (document.getElementById('research-raw-'+n)||{}).value || '';
  if(!researchText.trim()){ alert('Paste your raw research first.'); return; }
  saveDevField(n, 'script_research_raw', researchText);
  const loading = document.getElementById('organize-loading-'+n);
  const btn = document.getElementById('organize-research-btn-'+n);
  const rationaleEl = document.getElementById('organize-rationale-'+n);
  loading.style.display = '';
  if(btn) btn.disabled = true;
  try {
    const r = await fetch('/api/script/'+n+'/organize-research', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({research: researchText})});
    const d = await r.json();
    if(d.error){ alert(d.error); return; }
    const ideasEl = document.getElementById('ideas-text-'+n);
    if(ideasEl){ ideasEl.value = d.organized || ''; saveDevField(n, 'script_ideas', ideasEl.value); }
    if(rationaleEl) rationaleEl.textContent = d.rationale || '';
  } catch(e){ alert(e.message); }
  finally { loading.style.display = 'none'; if(btn) btn.disabled = false; }
}

// Turn the user's own research/ideas (step 4) into the script (step 5): verbatim
// locked intro + their notes, converted to script prose - no invented content.
async function writeScript(n) {
  const ideasText = (document.getElementById('ideas-text-'+n)||{}).value || '';
  if(!ideasText.trim()){ alert('Add your research/ideas above first.'); return; }
  saveDevField(n, 'script_ideas', ideasText);
  document.getElementById('outline-section-'+n).style.display = '';
  const loading = document.getElementById('outline-loading-'+n);
  const content = document.getElementById('outline-content-'+n);
  const writeBtn = document.getElementById('write-script-btn-'+n);
  const regenBtn = document.getElementById('outline-regen-btn-'+n);
  loading.style.display = ''; content.style.display = 'none';
  if(writeBtn) writeBtn.disabled = true;
  if(regenBtn) regenBtn.disabled = true;
  const introText = (document.getElementById('intro-text-'+n)||{}).value || '';
  try {
    const r = await fetch('/api/script/'+n+'/write-script', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({intro_script: introText, ideas: ideasText})});
    const d = await r.json();
    if(d.error){ loading.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(d.error)+'</p>'; return; }
    showOutline(n, d);
  } catch(e){ loading.innerHTML = '<p style="color:#c0392b;font-size:12.5px">'+esc(e.message)+'</p>'; }
  finally { if(writeBtn) writeBtn.disabled = false; if(regenBtn) regenBtn.disabled = false; }
  document.getElementById('outline-section-'+n).scrollIntoView({behavior:'smooth', block:'start'});
}

function showOutline(n, d) {
  const loading = document.getElementById('outline-loading-'+n);
  const content = document.getElementById('outline-content-'+n);
  loading.style.display = 'none'; content.style.display = '';
  const rat = document.getElementById('outline-rationale-'+n);
  if(rat) rat.textContent = d.rationale || '';
  const textEl = document.getElementById('outline-text-'+n);
  textEl.value = d.outline || '';
  bindAutosave(n, textEl, 'outline');
  const regenBtn = document.getElementById('outline-regen-btn-'+n);
  if(regenBtn) regenBtn.style.display = '';
}

// Show the chosen idea (title + angle + notes) at the top of the develop workshop,
// so its context is visible while picking the gap and thumbnail.
function renderIdeaContext(n, elId) {
  const el = document.getElementById(elId || ('tw-idea-ctx-'+n));
  if(!el) return;
  const c = WS[n].ideaCtx;
  if(!c || !(c.headline || c.topic)){ el.style.display='none'; return; }
  const name = c.headline || c.topic;
  el.style.display='block';
  el.innerHTML = '<div class="tw-ctx-lbl">The idea you are developing</div>'
    + '<div class="tw-ctx-title">'+esc(name)+'</div>'
    + '<div class="tw-ctx-meta">'+(c.format?'<span class="bi-slot-badge">'+esc(c.format)+'</span>':'')
      +(c.angle?'<span>'+esc(c.angle)+'</span>':'')+'</div>'
    + (c.description ? '<div class="tw-ctx-notes">'+esc(c.description)+'</div>' : '');
}

async function loadWinners(n) {
  const grid=document.getElementById('winners-grid-'+n);
  const pat=document.getElementById('winners-pattern-'+n);
  if(!grid) return;
  grid.innerHTML='<div class="loading-box" style="padding:24px"><div class="spinner"></div><p class="sub">Pulling the niche thumbnails to compare against&hellip;</p></div>';
  try {
    const r=await fetch('/api/winners/'+n);
    const d=await r.json();
    const ws=d.winners||[];
    if(d.niche_convention || d.pattern){
      pat.innerHTML=(d.niche_convention?'<div class="wp-block"><span class="wp-lbl">What the niche does (yours must break this)</span>'+esc(d.niche_convention)+'</div>':'')
        +(d.pattern?'<div class="wp-block"><span class="wp-lbl">The shared pattern</span>'+esc(d.pattern)+'</div>':'');
      pat.style.display='block';
    }
    if(!ws.length){ grid.innerHTML='<p style="font-size:12.5px;color:#6a7785">No niche thumbnails found to compare against.</p>'; return; }
    grid.innerHTML='';
    ws.forEach(w=>{
      const a=document.createElement('a');
      a.className='winner-card'; a.href=w.url||'#'; a.target='_blank'; a.rel='noopener';
      a.innerHTML='<img src="'+w.thumb+'" class="winner-img" loading="lazy" alt="">'
        +'<div class="winner-meta"><span class="winner-x">'+(w.outlier?Math.round(w.outlier)+'x':'')+'</span> '
        +esc((w.channel||'').slice(0,28))+'</div>';
      grid.appendChild(a);
    });
  } catch(e){ grid.innerHTML='<p style="font-size:12.5px;color:#c0392b">'+esc(e.message)+'</p>'; }
}

async function genThumbs(n) {
  const grid=document.getElementById('thumb-grid-'+n);
  const ai=document.getElementById('thumb-ai-'+n) && document.getElementById('thumb-ai-'+n).checked;
  grid.innerHTML='<div class="loading-box" style="padding:24px"><div class="spinner"></div>'
    +(ai?'<p class="sub">Generating your thumbnail visual with Higgsfield, then laying on the text&hellip; (~20s)</p>':'')+'</div>';
  const text=document.getElementById('thumb-text-'+n).value.trim();
  try {
    const r=await fetch('/api/thumbnails/'+n,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text, ai})});
    const d=await r.json();
    if(d.error){grid.innerHTML='<p style="color:#c0392b;font-size:13px">'+esc(d.error)+'</p>';return;}
    grid.innerHTML='';
    if(d.warning){const w=document.createElement('div');w.className='winners-note';w.style.gridColumn='1/-1';w.textContent=d.warning;grid.appendChild(w);}
    (d.images||[]).forEach((src,i)=>{
      const card=document.createElement('div'); card.className='thumb-card';
      card.innerHTML='<img src="'+src+'" class="thumb-img" alt="thumbnail option '+(i+1)+'">'
        +'<a class="thumb-dl" href="'+src+'" download="thumbnail_'+(i+1)+'.png">Download</a>';
      grid.appendChild(card);
    });
    if(!(d.images||[]).length) grid.innerHTML='<p style="font-size:13px;color:#6a7785">No thumbnails generated.</p>';
  } catch(e){grid.innerHTML='<p style="color:#c0392b;font-size:13px">'+esc(e.message)+'</p>';}
}

// _twState/_tw() cache the read-only AI thumbnail suggestion (loadThumbnailSuggestion,
// below) so reopening an idea doesn't re-run the LLM call. The old step-by-step workshop
// (gap -> design menu -> 15 concepts -> build) that used to live here was dropped.
const _twState = {};
function _tw(n) { if(!_twState[n]) _twState[n]={}; return _twState[n]; }

async function deliver(n) {
  const btn=document.getElementById('del-btn-'+n);
  const msg=document.getElementById('del-msg-'+n);
  btn.disabled=true; msg.textContent='Sending...';
  try {
    const r = await fetch('/api/deliver/'+n,{method:'POST'});
    const d = await r.json();
    if(d.ok){ph(n,'delivered');}
    else{btn.disabled=false; msg.textContent='Error: '+(d.error||'check logs'); msg.style.color='#c0392b';}
  } catch(e){btn.disabled=false; msg.textContent='Error: '+e.message; msg.style.color='#c0392b';}
}

// ── workshop HTML (generated client-side) ───────────────────────────────────
function mkWorkshopHTML(n, title, cluster) {
  return (

    // ── phase: topic research (step 1 — enter topic + view goal) ─────────────
    '<div id="ph-topic-research-'+n+'" style="display:none">'
    +'<div class="step-hd"><span class="step-num">1</span> Topic research</div>'
    +'<p style="font-size:13px;color:#55636f;margin-bottom:16px">Confirm the topic and set your view goal. We&#39;ll search YouTube to see whether this topic has potential.</p>'
    +'<div class="tr-form">'
    +'<label class="tr-lbl">Topic</label>'
    +'<input id="tr-topic-'+n+'" class="tr-inp" type="text" value="'+esc(title)+'" placeholder="e.g. How to build a cold email list">'
    +'<label class="tr-lbl">View goal (minimum views a video needs to be worth making)</label>'
    +'<input id="tr-goal-'+n+'" class="tr-inp" type="number" value="10000" min="100" step="1000">'
    +'<button id="tr-run-btn-'+n+'" class="btn btn-primary">Search YouTube &rarr;</button>'
    +'</div>'
    +'</div>'

    // ── phase: topic results (step 2 — show validation + competitors) ─────────
    +'<div id="ph-topic-results-'+n+'" style="display:none">'
    +'<div class="step-hd"><span class="step-num">2</span> Topic validation'
    +'<button id="tr-change-btn-'+n+'" class="btn-ghost" style="margin-left:12px;font-size:11px">← Change topic</button>'
    +'</div>'
    +'<div id="tr-results-'+n+'"></div>'
    +'</div>'

    // ── phase: 10-slot base ideas generator (step 3) ──────────────────────────
    +'<div id="ph-base-ideas-'+n+'" style="display:none">'
    +'<div class="step-hd"><span class="step-num">3</span> 10 base ideas'
    +'<button id="bi-back-btn-'+n+'" class="btn-ghost" style="margin-left:12px;font-size:11px">← Back to results</button>'
    +'</div>'
    +'<p style="font-size:13px;color:#55636f;margin-bottom:14px">Lock the ideas you like. Regenerate refreshes only the unlocked slots. Click any headline to write your own or tweak it. Ten locked is ideal, but you can proceed with '+MIN_LOCKED_TO_PROCEED+' or more.</p>'
    +'<div id="bi-grid-'+n+'" class="bi-grid"></div>'
    +'<div class="bi-actions">'
    +'<button id="bi-regen-btn-'+n+'" class="btn btn-secondary">Regenerate unlocked</button>'
    +'<button id="bi-verify-btn-'+n+'" class="btn btn-primary" disabled>Run verify checks &rarr;</button>'
    +'</div>'
    +'</div>'

    // ── phase: verify (step 4 — 5 checks per locked idea) ─────────────────────
    +'<div id="ph-verify-'+n+'" style="display:none">'
    +'<div class="step-hd"><span class="step-num">4</span> Verify'
    +'<button id="verify-back-btn-'+n+'" class="btn-ghost" style="margin-left:12px;font-size:11px">← Back to ideas</button>'
    +'</div>'
    +'<p style="font-size:13px;color:#55636f;margin-bottom:14px">Keep or cut each idea. Kept ideas go to your backlog.</p>'
    +'<div id="verify-cont-'+n+'"></div>'
    +'<div class="bi-actions" style="margin-top:16px">'
    +'<button id="verify-add-btn-'+n+'" class="btn btn-primary" disabled>Mark ideas to keep</button>'
    +'</div>'
    +'</div>'

    // ── phase: loading (used by develop flow) ─────────────────────────────────
    +'<div id="ph-loading-'+n+'" class="loading-box" style="display:none">'
    +'<div class="spinner"></div>'
    +'<p>Studying examples and finding content gaps&hellip;</p>'
    +'<p class="sub">Usually 1&ndash;2 minutes</p>'
    +'</div>'

    +'<div id="ph-concepts-'+n+'" style="display:none">'
    +'<div class="step-hd">What should the video be based on?</div>'
    +'<div id="orig-'+n+'" class="orig-box" onclick="useOriginal(\\''+n+'\\')">'
    +'<div class="orig-lbl">Base it on the original idea (the whole topic)</div>'
    +'<div class="orig-title">'+esc(title)+'</div>'
    +'<div class="orig-note">A broad pillar on this topic. The concepts below are angles within it, not the whole video.</div>'
    +'</div>'
    +'<div class="or-sep">or pick one specific angle</div>'
    +'<div id="cg-'+n+'" class="pick-grid"></div>'
    +'<div id="custom-'+n+'" class="custom-box">'
    +'<div class="custom-lbl">Or write your own idea</div>'
    +'<textarea id="own-'+n+'" class="custom-ta" rows="2" placeholder="A rough idea is fine. The next step does the deep research, finds the gaps, and shapes it into a brief."></textarea>'
    +'<button class="btn btn-primary" onclick="useOwnIdea(\\''+n+'\\')">Use my idea &rarr;</button>'
    +'</div>'
    +'<div id="sel-'+n+'" style="display:none"></div>'
    +'<div id="write2-'+n+'" class="write-bar" style="display:none">'
    +'<button class="btn btn-primary" onclick="enterThumbnail(\\''+n+'\\')">Title + Thumbnail &rarr;</button>'
    +'<span class="write-note">Decide your title and thumbnail first. The script comes after.</span>'
    +'</div>'
    +'</div>'

    +'<div id="ph-building-'+n+'" class="loading-box" style="display:none">'
    +'<div class="spinner"></div>'
    +'<p><strong>Content gap research.</strong> Reading comments on the top and related videos, mapping every unanswered question and gap, then writing your brief&hellip;</p>'
    +'<p class="sub">A few minutes. This is the step that makes the video better than what is out there.</p>'
    +'</div>'

    +'<div id="ph-thumbnail-'+n+'" style="display:none">'
    +'<div class="step-hd">Title and thumbnail (decide this before the script)</div>'
    +'<div id="tw-idea-ctx-'+n+'" class="tw-idea-ctx" style="display:none"></div>'
    +'<div id="tw-suggest-'+n+'" class="tw-suggest" style="display:none"></div>'
    +'<div class="thumbs-box">'

    +'<div class="tw-phase" id="tw-p2-'+n+'">'

    +'<div class="tw-field tw-confirm-box">'
    +'<label class="tw-lbl">Confirmed thumbnail direction - fill this in once YOU have actually decided (the suggestion above is only a starting reference, not a decision)</label>'
    +'<select id="confirmed-gap-type-'+n+'" class="tw-sel" style="max-width:260px">'
    +'<option value="">Gap type - not decided yet</option>'
    +'<option value="Moment">Moment</option><option value="Story">Story</option><option value="Result">Result</option>'
    +'<option value="Transform">Transform</option><option value="Novelty">Novelty</option>'
    +'</select>'
    +'<textarea id="confirmed-main-char-'+n+'" class="tw-textarea" rows="2" style="margin-top:8px" placeholder="What is actually the main character / focal point in the thumbnail you are going with?"></textarea>'
    +'</div>'

    +'<div class="tw-field"><label class="tw-lbl">My thumbnail idea - jot what you think would work, then build it in Higgsfield / Canva or hand it to a designer</label>'
    +'<textarea id="tw-notes-'+n+'" class="tw-textarea" rows="4" placeholder="e.g. Novelty gap: Netflix N stamped on a churn graph, red on grey, my shocked face bottom-left"></textarea></div>'

    +'<div class="tw-field">'
    +'<label class="tw-lbl">Stored thumbnails - build the final in Higgsfield / Canva, download it, then upload it here so everything for this video lives in one place. Mark the one you are going with as final.</label>'
    +'<div id="thumb-gallery-'+n+'" class="thumb-gallery"></div>'
    +'<input type="file" id="thumb-upload-input-'+n+'" accept="image/png,image/jpeg,image/webp,image/gif" multiple style="display:none">'
    +'<button class="btn btn-secondary" id="thumb-upload-btn-'+n+'" type="button">+ Upload thumbnail(s)</button>'
    +'<span id="thumb-upload-status-'+n+'" style="font-size:12px;color:var(--muted);margin-left:10px"></span>'
    +'</div>'

    +'<div class="tw-ref">'
    +'<div class="tw-ref-h">Everything you need to make a good thumbnail</div>'
    +'<p class="tw-ref-intro">The thumbnail has one job: open a curiosity gap - make the viewer need an answer, so they click.</p>'
    +'<div class="tw-ref-sec"><b>The 5 curiosity gap types</b> (pick the one that fits)<br>'
    +'&bull; <b>Moment</b> - a glimpse of the instant right before a powerful reaction; we click to find out what happened.<br>'
    +'&bull; <b>Story</b> - a character and tension that set up what happens next; we click for the resolution.<br>'
    +'&bull; <b>Result</b> - the sought-after end result (skill, product, outcome); we click to find out how.<br>'
    +'&bull; <b>Transformation</b> - a before and after side by side; we click for the process behind the change.<br>'
    +'&bull; <b>Novelty</b> - something we have never seen, best as a unique spin on something familiar.</div>'
    +'<div class="tw-ref-sec"><b>Scroll stoppers</b> (make the eye stop): faces with strong emotion, large numbers (especially money), danger/tension, bright saturated colour, movement, aesthetically pleasing imagery.</div>'
    +'<div class="tw-ref-sec"><b>The 3 Cs</b><br>'
    +'&bull; <b>Contents</b> - one main character (the single element carrying the gap; depends on your gap type - Moment and Story are usually a PERSON (the subject at peak emotion, or the character driving the story); Result, Transformation and Novelty usually are not (the result itself, the before/after pair, or the unexpected object)) plus supporting elements for context only.<br>'
    +'&bull; <b>Composition</b> - symmetrical (centred) or asymmetrical (rule of thirds). A leading line, arrow, or circle points the eye to the main character.<br>'
    +'&bull; <b>Contrast</b> - luminosity (light vs dark), saturation (colour vs greyscale), complementary colours, or a combination. Make the focal point impossible to miss.</div>'
    +'<div class="tw-ref-sec"><b>Text</b>: only if it adds to the story. 5 words max, legible sans-serif with outline and shadow, never covering the main character.</div>'
    +'<div class="tw-ref-sec"><b>Stand out</b>: go against the conventions of your niche - if everyone is minimal, go bold. Do not blend in.</div>'
    +'<div class="tw-ref-sec"><b>The 3 tests</b> (before you publish)<br>'
    +'&bull; <b>Clarity</b> - at sidebar size, can you read every word and identify every element without straining?<br>'
    +'&bull; <b>Contrast</b> - next to other thumbnails in your niche, does it interrupt the pattern and stop the scroll?<br>'
    +'&bull; <b>Glance</b> - shown on a phone for 2 seconds, what does someone else say they saw?</div>'
    +'</div>'
    +'</div>'

    +'</div>'
    +'<div class="write-bar">'
    +'<button class="btn btn-primary" onclick="enterScript(\\''+n+'\\')">Continue to script &rarr;</button>'
    +'<span class="write-note">Intro first, then an outline for the rest of the video.</span>'
    +'</div>'
    +'</div>'

    +'<div id="ph-script-'+n+'" style="display:none">'
    +'<div class="step-hd">Script (intro, then outline)'
    +'<button class="btn-ghost" onclick="backToThumbnail(\\''+n+'\\')" style="margin-left:12px;font-size:11px">&larr; Back to thumbnail</button>'
    +'</div>'
    +'<div id="script-idea-ctx-'+n+'" class="tw-idea-ctx" style="display:none"></div>'

    // ── STEP 1: the user's own notes (4 boxes, script only) ────────────────────
    +'<div class="script-section">'
    +'<div class="script-section-hd">1. Your intro notes</div>'
    +'<p class="tw-note">Your ideas for the script only, not the visuals. Fill in what you can - leave any box blank and I will fill that part in. Then I turn all of it into one flowing intro.</p>'

    +'<div class="tw-field"><label class="tw-lbl">Hook / first 5 seconds</label>'
    +'<div class="script-help">Your opening line. Basically the title written as a first line that makes them stay. You will probably nail this.</div>'
    +'<textarea id="intro-in-hook-'+n+'" class="tw-textarea" rows="2" placeholder="e.g. Netflix has a lower churn rate than almost any B2B SaaS. Here is what they do that you can copy."></textarea></div>'

    +'<div class="tw-field"><label class="tw-lbl">Curiosity gap</label>'
    +'<div class="script-help">The question(s) they need answered. Can be anything: 10 retention lessons from Netflix, the 10 steps to the formula, how to do XYZ, a number they have to know, something withheld. It may already be inside your hook - if so I will not repeat it; if it adds something new I will make it land.</div>'
    +'<textarea id="intro-in-gap-'+n+'" class="tw-textarea" rows="2" placeholder="e.g. the 10 specific retention mechanics Netflix uses, and which 3 actually apply to a startup"></textarea></div>'

    +'<div class="tw-field"><label class="tw-lbl">Context</label>'
    +'<div class="script-help">What this video does and why it matters to this viewer.</div>'
    +'<textarea id="intro-in-context-'+n+'" class="tw-textarea" rows="2" placeholder="e.g. why retention is the cheapest growth lever a founder has, and why most ignore it until it is too late"></textarea></div>'

    +'<div class="tw-field"><label class="tw-lbl">Input bias</label>'
    +'<div class="script-help">The work/research/effort worth surfacing - shown or told, it makes them value the video more. Skip if nothing fits.</div>'
    +'<textarea id="intro-in-bias-'+n+'" class="tw-textarea" rows="2" placeholder="e.g. I went through every Netflix shareholder letter and 40 retention studies to pull this together"></textarea></div>'

    +'<div style="margin-top:6px"><button class="btn btn-primary" id="intro-write-btn-'+n+'">Write my intro &rarr;</button></div>'
    +'</div>'

    // ── STEP 2+3 side by side: script left, visuals right, so you can read the
    //    script and jot visuals down without scrolling back and forth ──────────
    +'<div class="script-columns" id="script-columns-'+n+'">'

    // ── STEP 2: the flowing intro (script only) ────────────────────────────────
    +'<div class="script-section" id="intro-out-section-'+n+'" style="display:none">'
    +'<div class="script-section-hd">2. Your intro (script)<button class="btn-ghost" id="intro-regen-btn-'+n+'" style="margin-left:12px;font-size:11px;display:none">Regenerate</button></div>'
    +'<div id="intro-loading-'+n+'" class="loading-box" style="display:none;padding:20px 0"><div class="spinner"></div><p class="sub">Writing your intro&hellip; usually under 30 seconds</p></div>'
    +'<div id="intro-content-'+n+'" style="display:none">'
    +'<div id="intro-rationale-'+n+'" class="tw-suggest-why" style="margin-bottom:8px"></div>'
    +'<label class="tw-lbl">Intro script (edit freely)</label>'
    +'<textarea id="intro-text-'+n+'" class="tw-textarea" rows="9"></textarea>'
    +'<div style="margin-top:10px"><button class="btn btn-primary" id="intro-lock-btn-'+n+'">Lock intro &amp; suggest visuals &rarr;</button></div>'
    +'</div>'
    +'</div>'

    // ── STEP 3: intro visuals (show don\'t tell) ───────────────────────────────
    +'<div class="script-section" id="visuals-section-'+n+'" style="display:none">'
    +'<div class="script-section-hd">3. Intro visuals (show, don&#39;t tell)<button class="btn-ghost" id="visuals-regen-btn-'+n+'" style="margin-left:12px;font-size:11px;display:none">Regenerate</button></div>'
    +'<p class="tw-note">The intro has to work with no sound (autoplay). These are suggested visuals for your locked intro - edit freely.</p>'
    +'<div id="visuals-loading-'+n+'" class="loading-box" style="display:none;padding:20px 0"><div class="spinner"></div><p class="sub">Suggesting visuals&hellip; usually under 30 seconds</p></div>'
    +'<div id="visuals-content-'+n+'" style="display:none">'
    +'<div id="visuals-rationale-'+n+'" class="tw-suggest-why" style="margin-bottom:8px"></div>'
    +'<textarea id="visuals-text-'+n+'" class="tw-textarea" rows="10"></textarea>'
    +'<div style="margin-top:10px"><button class="btn btn-primary" id="visuals-lock-btn-'+n+'">Lock visuals &rarr;</button></div>'
    +'</div>'
    +'</div>'
    +'</div>'

    // ── STEP 4: the user's own research/ideas for the body of the video ────────
    +'<div class="script-section" id="ideas-section-'+n+'" style="display:none">'
    +'<div class="script-section-hd">4. Your research &amp; ideas</div>'
    +'<p class="tw-note">Paste your raw research below and I will organise it into Setup / Progress / Payoff per beat, with every non-obvious term defined - or skip that and write/paste already-organised notes straight into the box underneath. Either way, this gets turned into the script exactly as written: no new points added, nothing invented.</p>'

    +'<div class="tw-field">'
    +'<label class="tw-lbl">Raw research (optional - paste from Perplexity, etc.)</label>'
    +'<textarea id="research-raw-'+n+'" class="tw-textarea" rows="20" placeholder="Paste your raw research here - no length limit, drag the corner to resize taller if you need more room"></textarea>'
    +'<div style="margin-top:8px"><button class="btn-ghost" id="organize-research-btn-'+n+'">Organise into framework &rarr;</button></div>'
    +'<div id="organize-loading-'+n+'" class="loading-box" style="display:none;padding:12px 0"><div class="spinner"></div><p class="sub">Organising into Setup / Progress / Payoff&hellip; usually 30-60 seconds</p></div>'
    +'<div id="organize-rationale-'+n+'" class="tw-suggest-why" style="margin-top:6px"></div>'
    +'</div>'

    +'<label class="tw-lbl" style="margin-top:14px;display:block">Your ideas (organised notes - edit freely before scripting)</label>'
    +'<textarea id="ideas-text-'+n+'" class="tw-textarea" rows="20" placeholder="e.g. your researched points, one per lesson/step/section, in the order you want them in the video"></textarea>'
    +'<div style="margin-top:10px"><button class="btn btn-primary" id="write-script-btn-'+n+'">Turn into script &rarr;</button></div>'
    +'</div>'

    // ── STEP 5: the script (verbatim intro + ideas turned into script prose) ───
    +'<div class="script-section" id="outline-section-'+n+'" style="display:none">'
    +'<div class="script-section-hd">5. Your script<button class="btn-ghost" id="outline-regen-btn-'+n+'" style="margin-left:12px;font-size:11px;display:none">Regenerate</button></div>'
    +'<p class="tw-note" id="outline-locked-note-'+n+'">Your locked intro, verbatim, followed by your research and ideas turned into script prose - same points, same order, nothing added.</p>'
    +'<div id="outline-loading-'+n+'" class="loading-box" style="display:none;padding:20px 0"><div class="spinner"></div><p class="sub">Writing the script&hellip; usually 30-90 seconds</p></div>'
    +'<div id="outline-content-'+n+'" style="display:none">'
    +'<div id="outline-rationale-'+n+'" class="tw-suggest-why" style="margin-bottom:8px"></div>'
    +'<textarea id="outline-text-'+n+'" class="tw-textarea" rows="16"></textarea>'
    +'</div>'
    +'</div>'

    // ── always-visible reference: the 4 jobs + examples (from the study/skill) ──
    +'<div class="tw-ref">'
    +'<div class="tw-ref-h">What makes a good intro (reference)</div>'
    +'<p class="tw-ref-intro">The four jobs of an intro, in order. Keep this open while you fill in your notes above.</p>'
    +'<div class="tw-ref-sec"><b>1. Hook / first 5 seconds</b> - the opening line matches and pays off the title, so the viewer knows they are in the right place and stays. <i>e.g. "Netflix has a lower churn rate than almost any B2B SaaS."</i></div>'
    +'<div class="tw-ref-sec"><b>2. Curiosity gap</b> - open a question they need answered; our brains want closure. It can be almost anything: <i>10 retention lessons from Netflix</i>, <i>the 10 steps to the formula</i>, <i>how to do XYZ</i>, a number they have to know, or something withheld/blurred. Often the hook already opens it - only add a separate gap if it adds something new.</div>'
    +'<div class="tw-ref-sec"><b>3. Context</b> - what this video does and why it matters to this viewer. <i>e.g. "Retention is the cheapest growth lever you have, and most founders ignore it."</i></div>'
    +'<div class="tw-ref-sec"><b>4. Input bias</b> - show or tell the work behind it; effort shown makes them value it more. <i>e.g. "I went through every Netflix shareholder letter and 40 retention studies."</i></div>'
    +'<div class="tw-ref-sec"><b>Signpost the shape</b> - the intro should make clear what is coming (a story, a 3-part system, 10 lessons), so the outline can follow it.</div>'
    +'<div class="tw-ref-sec"><b>Then, visuals: show, do not just tell</b> - many watch with no sound (autoplay). The intro must work silently: front-load pace (more cuts/visuals/angles early), first shot matches the thumbnail. That is step 3, after you lock the script.</div>'
    +'</div>'

    // ── always-visible reference: visual craft, for writing the visuals beats ──
    +'<div class="tw-ref">'
    +'<div class="tw-ref-h">How to show it (visual craft reference)</div>'
    +'<p class="tw-ref-intro">Video-editing notes. Keep this open while writing beats in step 3.</p>'
    +'<div class="tw-ref-sec"><b>Content - what&#39;s on screen</b> - a mix of A-roll and B-roll. Five B-roll shot types: <i>wide</i> (establish location), <i>medium</i> (subject + environment), <i>close-up</i> (highlight a detail), <i>extreme wide</i> (scale/awe), <i>extreme close-up</i> (micro detail, drama). Also available: text on screen, screen recordings, images/icons, external clips, motion graphics (most effects only need 3 keyframes - position, scale, opacity).</div>'
    +'<div class="tw-ref-sec"><b>Clarity - make the focal point obvious</b> - centre it or use the rule of thirds. Draw the eye with a mask/blur on the background, a quick zoom, movement in the shot, or a highlight/circle/arrow. Make it effortless to follow.</div>'
    +'<div class="tw-ref-sec"><b>Continuity - cut it so it feels smooth</b> - straight cuts (simple, can feel abrupt), J-cuts (next clip&#39;s audio arrives early), L-cuts (previous audio carries over), match cuts (visual similarity links two unrelated clips). Transitions: dissolves/crossfades (blend), slides (in/out of full-screen graphics), whips (keep energy through motion). If two clips don&#39;t connect, bridge with animation, text, or B-roll. Keep the focal point in the same place across a cut (e.g. hold the eyes steady through a zoom-in) - moving it forces the viewer to hunt and creates friction.</div>'
    +'<div class="tw-ref-sec"><b>Style - glue it together</b> - consistent colour grading across every clip. Text, overlays, and motion graphics should share the same font, colour palette (navy / deep green / cream), and animation style, so every video feels part of the same channel.</div>'
    +'</div>'
    +'</div>'
    +'<div id="ph-brief-'+n+'" style="display:none">'
    +'<div id="brief-content-'+n+'"></div>'
    +'<div class="deliver-bar">'
    +'<button class="btn btn-primary" id="del-btn-'+n+'" onclick="deliver(\\''+n+'\\')">Send to Notion &rarr;</button>'
    +'<span id="del-msg-'+n+'" style="font-size:13px"></span>'
    +'</div>'
    +'</div>'

    +'<div id="ph-delivered-'+n+'" class="delivered-box" style="display:none">'
    +'<p>Saved to Notion</p>'
    +'<p class="sub">Open your Notion content DB to see it.</p>'
    +'</div>'
  );
}

// ── ideas filter ─────────────────────────────────────────────────────────────
function filterIdeas() {
  const q=document.getElementById('q').value.toLowerCase().trim();
  const newOnly=document.getElementById('f-new').checked;
  const srcOn=[...document.querySelectorAll('.src-filter:checked')].map(b=>b.value);
  const KNOWN=['video','search','news','comments','question'];
  let any=false;
  document.querySelectorAll('.idea-card').forEach(c => {
    let match = !q || c.dataset.text.toLowerCase().includes(q);
    if(newOnly && c.dataset.new!=='1') match=false;
    if(KNOWN.includes(c.dataset.source) && !srcOn.includes(c.dataset.source)) match=false;
    c.style.display=match?'':'none';
    if(match)any=true;
  });
  document.querySelectorAll('.cluster').forEach(cl => {
    const vis=[...cl.querySelectorAll('.idea-card')].some(c=>c.style.display!=='none');
    cl.style.display=vis?'':'none';
    if(vis&&(q||newOnly))cl.open=true;
  });
  document.getElementById('no-results').style.display=any?'none':'block';
}
window.addEventListener('DOMContentLoaded', filterIdeas);

function esc(s){const d=document.createElement('div');d.textContent=s||'';return d.innerHTML;}

// ── backlog: add your own idea ────────────────────────────────────────────────
// Ideas conceived outside the tool (the podcast -> newsletter -> video pipeline makes
// one every issue) never pass through Inspiration -> topic research -> verify, which
// was the only route into the backlog. This is the direct door to the same store.
function setBlfMsg(text, kind){
  const el=document.getElementById('blf-msg');
  el.textContent=text||'';
  el.className='blf-msg'+(kind?' '+kind:'');
}

function toggleOwnIdea(){
  const form=document.getElementById('blf-form');
  const opening=!form.classList.contains('open');
  if(opening && !form.dataset.filled){
    const opt=o=>'<option value="'+esc(o.key)+'">'+esc(o.label||o.key)+'</option>';
    document.getElementById('blf-format').innerHTML=FORMAT_PALETTE.map(opt).join('');
    document.getElementById('blf-angle').innerHTML=ANGLE_PALETTE.map(opt).join('');
    form.dataset.filled='1';
  }
  form.classList.toggle('open', opening);
  setBlfMsg('','');
  if(opening) document.getElementById('blf-headline').focus();
}

async function saveOwnIdea(){
  const headline=document.getElementById('blf-headline').value.trim();
  // Topic feeds the YouTube reference search; fall back to the headline if left blank.
  const topic=document.getElementById('blf-topic').value.trim()||headline;
  const format=document.getElementById('blf-format').value;
  const angle=document.getElementById('blf-angle').value;
  const viewGoal=parseInt(document.getElementById('blf-viewgoal').value,10);
  const description=document.getElementById('blf-desc').value.trim();
  if(!headline){ setBlfMsg('Give the video idea a name.','err'); return; }
  if(!format||!angle){ setBlfMsg('Pick a format and an angle.','err'); return; }
  if(!viewGoal||viewGoal<1){ setBlfMsg('View goal must be 1 or more.','err'); return; }
  const btn=document.getElementById('blf-save');
  btn.disabled=true; btn.textContent='Adding...';
  setBlfMsg('','');
  try{
    const r=await fetch('/api/backlog/add',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({topic:topic, format:format, angle:angle, headline:headline,
        description:description, view_goal:viewGoal, source_id:null})});
    if(!r.ok){
      const e=await r.json().catch(()=>({}));
      throw new Error(e.error||('HTTP '+r.status));
    }
    document.getElementById('blf-headline').value='';
    document.getElementById('blf-topic').value='';
    document.getElementById('blf-desc').value='';
    await loadBacklog();
    setBlfMsg('Added. It is in the backlog below, ready to develop.','ok');
    document.getElementById('blf-headline').focus();
  }catch(err){
    console.error('Add own idea failed',err);
    setBlfMsg('Could not add it: '+err.message,'err');
  }finally{
    btn.disabled=false; btn.textContent='Add to backlog';
  }
}

// ── backlog (load on init) ────────────────────────────────────────────────────
async function loadBacklog() {
  try {
    const r=await fetch('/api/backlog/list');
    const d=await r.json();
    const grid=document.getElementById('backlog-grid');
    if(!d.ideas||d.ideas.length===0){
      grid.innerHTML='<p style="color:#6a7785;padding:30px 0">No ideas in backlog yet. Explore an inspiration idea and verify it to add to backlog.</p>';
      return;
    }
    grid.innerHTML='';
    window.BACKLOG_IDEAS = {};
    d.ideas.forEach(idea=>{
      window.BACKLOG_IDEAS[idea.id] = idea;
      const item=document.createElement('div');
      item.className='backlog-item';
      const date=new Date(idea.created_at);
      const dateStr=date.toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric'});
      const ideaName = idea.headline || idea.topic;
      const subLine = (idea.headline && idea.headline !== idea.topic)
        ? `<div class="backlog-item-sub">${esc(idea.topic)}</div>` : '';
      const tip = idea.description
        ? `<span class="bl-tip-icon">ⓘ</span><div class="bl-tip">${esc(idea.description)}</div>` : '';
      item.innerHTML=`
        <div class="bl-title">${esc(ideaName)}${tip}</div>
        ${subLine}
        <div class="backlog-item-meta">
          <span style="background:#d4edda;color:#155724">${esc(idea.format)}</span>
          <span>${esc(idea.angle)}</span>
        </div>
        <div class="backlog-item-meta" style="font-size:11px;color:#9a9a9a">Added ${dateStr} • View goal: ${idea.view_goal}</div>
        <div class="backlog-item-actions">
          <button class="btn-develop${idea.started ? ' btn-resume' : ''}">${idea.started ? 'Resume ▸' : 'Develop'}</button>
          <button class="btn-remove-backlog" title="Remove from backlog">×</button>
        </div>
      `;
      // Bound directly (not inline onclick) - a headline containing an apostrophe
      // (e.g. "Five Retention Emails I'd Send") breaks a single-quoted inline handler string.
      item.querySelector('.btn-develop').onclick = () => developIdea(idea.id, ideaName);
      item.querySelector('.btn-remove-backlog').onclick = () => removeFromBacklog(idea.id);
      grid.appendChild(item);
    });
  } catch(e){
    console.error('Backlog load failed:',e);
    document.getElementById('backlog-grid').innerHTML='<p style="color:#c0392b">Error loading backlog</p>';
  }
}
window.addEventListener('DOMContentLoaded', loadBacklog);

// ── question bank (add / reject) ─────────────────────────────────────────────
window.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.cluster-select').forEach(sel=>{
    CLUSTERS_LIST.forEach(c=>{ const o=document.createElement('option'); o.value=c; o.textContent=c; sel.appendChild(o); });
  });
});

function toggleAddBox(id) {
  const el = document.getElementById(id+'-bar');
  const showing = el.style.display !== 'none';
  el.style.display = showing ? 'none' : 'flex';
  if (!showing) document.getElementById(id).focus();
}

async function addQuestion() {
  const inp=document.getElementById('addq');
  const text=(inp.value||'').trim();
  if(!text) return;
  const cluster=document.getElementById('addq-cluster').value;
  const btn=event && event.target && event.target.tagName==='BUTTON' ? event.target : null;
  try {
    const r=await fetch('/api/questions/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,cluster})});
    const d=await r.json();
    if(d.duplicate){ inp.style.borderColor='#c0392b'; setTimeout(()=>inp.style.borderColor='',1200); return; }
    location.reload();   // simplest: re-render with the new question in place
  } catch(e){ alert('Error: '+e.message); }
}

async function rejectQuestion(el, fp) {
  el.stopPropagation && el.stopPropagation();
  const card=el.closest('.idea-card');
  try {
    await fetch('/api/questions/reject',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fp})});
    if(card) card.remove();
  } catch(e){ alert('Error: '+e.message); }
}

// ── Learn/Ideas lens ─────────────────────────────────────────────────────────
// One blended pool, two sorts of the SAME cards within each topic group: Learn =
// freshest first (the daily-scroll habit), Ideas = best video potential (score,
// already the order the server renders - outlier ratio x demand x cluster weight).
let currentLens = localStorage.getItem('lens') || 'learn';

function setLens(mode) {
  currentLens = mode;
  localStorage.setItem('lens', mode);
  document.getElementById('lens-btn-learn').classList.toggle('active', mode==='learn');
  document.getElementById('lens-btn-ideas').classList.toggle('active', mode==='ideas');
  document.querySelectorAll('.cluster-grid').forEach(grid => {
    const cards=[...grid.querySelectorAll('.idea-card')];
    cards.sort((a,b) => mode==='learn'
      ? (b.dataset.firstSeen||'').localeCompare(a.dataset.firstSeen||'')
      : (parseFloat(b.dataset.score)||0) - (parseFloat(a.dataset.score)||0));
    cards.forEach(c => grid.appendChild(c));
  });
}
window.addEventListener('DOMContentLoaded', () => setLens(currentLens));

// ── save to archive / dismiss ("delete the rest") ───────────────────────────
function saveToArchive(btn) {
  const card=btn.closest('.idea-card');
  const payload={
    id: card.dataset.fp, label: card.dataset.title, cluster: card.dataset.cluster,
    why: card.dataset.why, source_label: card.dataset.srcLabel, url: card.dataset.url,
    outlier_ratio: card.dataset.outlier,
  };
  if(!payload.id){ alert('Nothing to save yet.'); return; }
  fetch('/api/archive/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    .then(r=>r.json()).then(()=>{
      btn.textContent='Saved ✓'; btn.classList.add('saved'); btn.disabled=true;
      const toast=document.getElementById('undo-toast');
      toast.innerHTML = 'Saved to your <a onclick="switchTab(\\'archive\\')">Archive tab</a>';
      toast.classList.add('show');
      clearTimeout(window._undoTimer);
      window._undoTimer=setTimeout(()=>toast.classList.remove('show'), 5000);
    })
    .catch(e=>alert('Error: '+e.message));
}

let _lastDismissed=null;
function dismissCard(btn) {
  const card=btn.closest('.idea-card');
  const fp=card.dataset.fp;
  if(!fp) return;
  const title=card.dataset.title;
  const grid=card.closest('.cluster-grid');
  card.remove();
  fetch('/api/feed/dismiss',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fp})}).catch(e=>console.error(e));
  _lastDismissed={fp,title};
  const toast=document.getElementById('undo-toast');
  toast.innerHTML = 'Dismissed "'+esc(title)+'" <a onclick="undoDismiss()">Undo</a>';
  toast.classList.add('show');
  clearTimeout(window._undoTimer);
  window._undoTimer=setTimeout(()=>toast.classList.remove('show'), 6000);
  if(grid && !grid.querySelector('.idea-card')) grid.closest('.cluster').style.display='none';
}
function undoDismiss() {
  if(!_lastDismissed) return;
  fetch('/api/feed/undismiss',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fp:_lastDismissed.fp})})
    .then(()=>location.reload()).catch(e=>alert('Error: '+e.message));
}

// ── archive tab ───────────────────────────────────────────────────────────────
async function loadArchive() {
  try {
    const r=await fetch('/api/archive/list');
    const d=await r.json();
    const grid=document.getElementById('archive-grid');
    if(!d.items||d.items.length===0){
      grid.innerHTML='<p style="color:#6a7785;padding:30px 0">Nothing saved yet. Hit "💾 Save" on any card in Inspiration.</p>';
      return;
    }
    grid.innerHTML='';
    d.items.forEach(item=>{
      const el=document.createElement('div');
      el.className='backlog-item';
      const color=CLUSTER_COLORS[item.cluster]||'#7a8a99';
      const link=item.url ? '<a class="source-link" href="'+esc(item.url)+'" target="_blank" title="View source">🔗</a>' : '';
      el.innerHTML=`
        <div class="bl-title">${esc(item.label)}</div>
        <div class="backlog-item-meta">
          <span style="background:${color};color:#fff">${esc(item.cluster)}</span>
          <span>${esc(item.source_label||'')}</span>
          ${link}
        </div>
        <div class="backlog-item-meta" style="font-size:11px;color:#9a9a9a">${esc(item.why||'')}</div>
        <div class="backlog-item-actions">
          <button class="btn-develop">Explore</button>
          <button class="btn-remove-backlog" title="Remove from archive">×</button>
        </div>
      `;
      el.querySelector('.btn-develop').onclick = () => developArchived(item.id, item.label);
      el.querySelector('.btn-remove-backlog').onclick = () => {
        fetch('/api/archive/remove/'+item.id,{method:'POST'}).then(loadArchive);
      };
      grid.appendChild(el);
    });
  } catch(e){
    console.error('Archive load failed:',e);
    document.getElementById('archive-grid').innerHTML='<p style="color:#c0392b">Error loading archive</p>';
  }
}
window.addEventListener('DOMContentLoaded', loadArchive);

// ── sources tab ───────────────────────────────────────────────────────────────
let SOURCES = [];
const KIND_LABEL = {keyword: 'Keyword search', channel: 'Channel', news: 'News feed', manual: 'Manual (no feed)'};

async function loadSources() {
  try {
    const r = await fetch('/api/sources/list');
    const d = await r.json();
    SOURCES = d.items || [];
    renderSources();
  } catch(e) {
    console.error('Sources load failed:', e);
    document.getElementById('sources-list').innerHTML = '<p style="color:#c0392b">Error loading sources</p>';
  }
}
window.addEventListener('DOMContentLoaded', loadSources);

function renderSources() {
  const q = (document.getElementById('sources-q').value || '').toLowerCase().trim();
  const byCluster = {};
  SOURCES.forEach((s, idx) => { s._idx = idx; });   // stable index, never string-embedded
  SOURCES.filter(s => !q || s.label.toLowerCase().includes(q) || s.cluster.toLowerCase().includes(q))
    .forEach(s => { (byCluster[s.cluster] = byCluster[s.cluster] || []).push(s); });

  const container = document.getElementById('sources-list');
  const clusters = Object.keys(byCluster).sort();
  if (!clusters.length) { container.innerHTML = '<p style="color:#6a7785;padding:30px 0">No sources match that filter.</p>'; return; }

  container.innerHTML = clusters.map(cluster => {
    const color = CLUSTER_COLORS[cluster] || '#7a8a99';
    const rows = byCluster[cluster].map(s => `
      <div class="source-row" data-idx="${s._idx}">
        <span class="src-kind">${KIND_LABEL[s.kind] || s.kind}</span>
        <span class="src-label" title="Click to rename">${esc(s.label)}</span>
        <a class="source-link" href="${esc(s.link)}" target="_blank" title="Visit">🔗</a>
        <button class="src-remove" title="Remove for good">Remove</button>
      </div>`).join('');
    return `<details class="cluster" open>
      <summary class="cluster-hd"><span class="dot" style="background:${color}"></span><span>${esc(cluster)}</span><em>${byCluster[cluster].length}</em><span class="chev">›</span></summary>
      <div class="source-rows">${rows}</div>
    </details>`;
  }).join('');

  // Bind by closure (not inline handlers) - labels/queries can contain characters
  // (apostrophes, quotes) that break string-embedded inline handler attributes.
  container.querySelectorAll('.source-row').forEach(row => {
    const s = SOURCES[parseInt(row.dataset.idx, 10)];
    row.querySelector('.src-label').onclick = () => renameSource(s, row);
    row.querySelector('.src-remove').onclick = () => removeSource(s, row);
  });
}

async function renameSource(s, row) {
  const next = prompt('Rename this source:', s.label);
  if (next === null || !next.trim() || next.trim() === s.label) return;
  const label = next.trim();
  try {
    await fetch('/api/sources/rename', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({kind:s.kind, id:s.id, label})});
    s.label = label;
    row.querySelector('.src-label').textContent = label;
  } catch(e) { alert('Error: '+e.message); }
}

async function removeSource(s, row) {
  if (!confirm('Remove "'+s.label+'" for good? This deletes it from config/sources.yaml - not reversible from the UI.')) return;
  try {
    await fetch('/api/sources/remove', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({kind:s.kind, id:s.id})});
    SOURCES = SOURCES.filter(x => x !== s);
    renderSources();
  } catch(e) { alert('Error: '+e.message); }
}

// ── paste-a-link add-source box ─────────────────────────────────────────────
async function addSource() {
  const inp=document.getElementById('addsrc');
  const labelInp=document.getElementById('addsrc-label');
  const url=(inp.value||'').trim();
  const label=(labelInp.value||'').trim();
  const msg=document.getElementById('addsrc-msg');
  if(!url) return;
  const cluster=document.getElementById('addsrc-cluster').value;
  msg.textContent='Resolving...'; msg.className='addsrc-msg';
  try {
    const r=await fetch('/api/sources/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,cluster,label})});
    const d=await r.json();
    if(d.error){ msg.textContent=d.error; msg.className='addsrc-msg err'; return; }
    msg.textContent = d.kind==='manual'
      ? 'Added as a manual source: '+(d.title||url)+' — no RSS feed found, so it will NOT appear in the mined feed. Tracked in Sources for reference only; visit it yourself.'
      : 'Added '+(d.kind==='channel'?'channel':'feed')+': '+(d.title||url)+' — it will show up after the next mine run.';
    msg.className='addsrc-msg ok';
    inp.value=''; labelInp.value='';
    if (typeof loadSources === 'function') loadSources();
  } catch(e){ msg.textContent='Error: '+e.message; msg.className='addsrc-msg err'; }
}

// ── backlog management ─────────────────────────────────────────────────────────
async function removeFromBacklog(ideaId) {
  if(!confirm('Remove this idea from backlog?')) return;
  try {
    await fetch('/api/backlog/remove/'+ideaId,{method:'POST'});
    loadBacklog();
  } catch(e){ alert('Error: '+e.message); }
}

// ── formats & angles key (rendered from the injected palettes) ───────────────
function renderKey() {
  const fmt = document.getElementById('key-formats');
  const ang = document.getElementById('key-angles');
  if(!fmt || !ang) return;
  const item = (it, showBrand) => {
    const brand = showBrand
      ? (it.default ? '<span class="key-badge key-on">on-brand</span>'
                    : '<span class="key-badge key-off">off by default</span>')
      : '';
    const ex = it.example ? '<div class="key-ex">e.g. &ldquo;'+esc(it.example)+'&rdquo;</div>' : '';
    return '<div class="key-item"><div class="key-item-h"><span class="key-label">'+esc(it.label)+'</span>'+brand
      +'</div><div class="key-desc">'+esc(it.desc||'')+'</div>'+ex+'</div>';
  };
  fmt.innerHTML = '<h3 class="key-h">Formats <span class="key-count">'+FORMAT_PALETTE.length+'</span></h3>'
    + '<p class="key-sub">The shape of the video, the core reason someone clicks. On-brand formats are ticked by default at the generate step.</p>'
    + '<div class="key-grid">'+FORMAT_PALETTE.map(f=>item(f,true)).join('')+'</div>';
  ang.innerHTML = '<h3 class="key-h">Angles <span class="key-count">'+ANGLE_PALETTE.length+'</span></h3>'
    + '<p class="key-sub">The spin that makes a base idea click-worthy. Often the strongest ideas stack two. This list grows over time.</p>'
    + '<div class="key-grid">'+ANGLE_PALETTE.map(a=>item(a,false)).join('')+'</div>';
}
window.addEventListener('DOMContentLoaded', renderKey);

// ── concept type selection (persisted) ───────────────────────────────────────
function selectedTypes() {
  const boxes=[...document.querySelectorAll('.t-type')];
  if(!boxes.length) return ['tutorial']; // bar moved to the generate step; safe default
  let picked=boxes.filter(b=>b.checked).map(b=>b.value);
  if(!picked.length){ boxes[0].checked=true; picked=[boxes[0].value]; } // never empty
  return picked;
}
function saveTypes(){ localStorage.setItem('ce_types', JSON.stringify(selectedTypes())); }
window.addEventListener('DOMContentLoaded', () => {
  let saved=null;
  try { saved=JSON.parse(localStorage.getItem('ce_types')||'null'); } catch(e){}
  if(saved && saved.length){
    document.querySelectorAll('.t-type').forEach(b=>{ b.checked=saved.includes(b.value); });
  }
  document.querySelectorAll('.t-type').forEach(b=>b.addEventListener('change', saveTypes));
});
</script>
</body>
</html>"""

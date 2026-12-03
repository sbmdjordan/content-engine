"""Generate a static ideas dashboard from data/ideas.json.

Opens in the browser after 'mine' runs. Each card shows the ranked idea with
its signal reason and a copy-to-clipboard button for the brief command.
"""

import html
import json
import os


CLUSTER_COLOR = {
    "cold-email-gtm": "#1f6f43",
    "ai-marketing": "#2f8f6b",
    "internet-digital-marketing": "#8a7a2f",
    "productised-founder-led": "#3f6f8f",
}

SOURCE_LABEL = {
    "youtube": "video",
    "search": "search",
    "news": "news",
    "comments": "comments",
    "autocomplete": "search",
}


def _esc(s):
    return html.escape(str(s or ""))


def _why(idea):
    members = idea.get("members", [])
    top = members[0] if members else {}
    src = (top.get("source") or "").lower()
    if src == "youtube":
        ch = top.get("channel_title") or "the channel"
        ratio = top.get("outlier_ratio", 0)
        return f"{ratio}x over {ch}'s usual views"
    if src in ("search", "autocomplete"):
        return "people are actively searching this on YouTube"
    if src == "news":
        return "trending in the news right now"
    if src == "comments":
        return "people keep asking this in the comments"
    return ""


def _source_label(idea):
    members = idea.get("members", [])
    top = members[0] if members else {}
    src = (top.get("source") or "").lower()
    return SOURCE_LABEL.get(src, src or "idea")


def _top_url(idea):
    members = idea.get("members", [])
    top = members[0] if members else {}
    return top.get("url") or ""


def _card(idea, n):
    cluster = idea.get("cluster", "other")
    color = CLUSTER_COLOR.get(cluster, "#7a8a99")
    label = idea.get("label", "")
    score = idea.get("score", 0)
    why = _why(idea)
    src_label = _source_label(idea)
    url = _top_url(idea)
    cmd = f"python -m src brief {n}"

    link_part = ""
    if url:
        link_part = f'<a class="src-link" href="{_esc(url)}" target="_blank" onclick="event.stopPropagation()">{_esc(src_label)} &#8599;</a>'
    else:
        link_part = f'<span class="src-badge">{_esc(src_label)}</span>'

    return f"""<div class="idea-card" data-cmd="{_esc(cmd)}">
  <div class="card-top">
    <span class="rank">#{n}</span>
    <span class="tag" style="background:{color}">{_esc(cluster)}</span>
    <span class="score">{score:.2f}</span>
  </div>
  <div class="card-title">{_esc(label)}</div>
  <div class="card-why">{_esc(why)}</div>
  <div class="card-foot">
    {link_part}
    <button class="brief-btn" onclick="copyCmd(this, '{_esc(cmd)}')">Copy brief command</button>
  </div>
</div>"""


def render(ideas):
    if not ideas:
        cards_html = '<p class="empty">No ideas yet. Run <code>python -m src mine</code> first.</p>'
    else:
        cards_html = "\n".join(_card(idea, i + 1) for i, idea in enumerate(ideas))

    return (_TEMPLATE
            .replace("{{COUNT}}", str(len(ideas)))
            .replace("{{CARDS}}", cards_html))


def build_mine_page(cfg, ideas, out_path=None):
    if out_path is None:
        out_path = os.path.join(cfg.root, "docs", "mine.html")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(render(ideas))
    return out_path


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Content Engine - Ideas</title>
<style>
  :root{--ocean:#001026;--jungle:#113a1e;--line:#e4e8ec;--muted:#6a7785;--bg:#f6f8fa;--card:#fff}
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#16202a;background:var(--bg);line-height:1.5}
  .wrap{max-width:960px;margin:0 auto;padding:0 20px}
  header{background:var(--ocean);color:#fff;padding:26px 0 22px}
  .eyebrow{font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#7fa8c9;font-weight:600}
  header h1{font-size:26px;font-weight:700;margin-top:4px}
  header .sub{color:#9fb4c7;font-size:13px;margin-top:6px}
  .how{background:#eef4f0;border:1px dashed #b9d2c4;border-radius:12px;padding:14px 18px;color:#3f6b54;font-size:13px;margin:24px 0 20px;line-height:1.6}
  .how code{background:#d4e8db;padding:1px 6px;border-radius:4px;font-family:monospace;font-size:12px}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px;padding-bottom:40px}
  .idea-card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;cursor:default;transition:.15s}
  .idea-card:hover{border-color:var(--jungle);box-shadow:0 4px 14px rgba(17,58,30,.08)}
  .card-top{display:flex;align-items:center;gap:8px;margin-bottom:10px}
  .rank{font-size:13px;font-weight:800;color:var(--muted);min-width:24px}
  .tag{color:#fff;font-size:10px;font-weight:700;padding:2px 9px;border-radius:20px;text-transform:capitalize;flex:1}
  .score{font-size:11px;font-weight:700;color:var(--muted);background:#eef1f4;padding:2px 7px;border-radius:8px;white-space:nowrap}
  .card-title{font-weight:700;font-size:15px;margin-bottom:6px;line-height:1.35}
  .card-why{font-size:12.5px;color:#55636f;margin-bottom:12px;min-height:18px}
  .card-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .src-link,.src-badge{font-size:11px;font-weight:600;color:#3f6f8f;text-decoration:none;white-space:nowrap}
  .src-link:hover{text-decoration:underline}
  .brief-btn{font-size:11px;font-weight:700;background:var(--jungle);color:#fff;border:none;border-radius:8px;padding:5px 12px;cursor:pointer;transition:.12s;white-space:nowrap}
  .brief-btn:hover{background:#1a5530}
  .brief-btn.copied{background:#2d7a48}
  .empty{color:var(--muted);padding:40px;text-align:center}
  footer{color:var(--muted);font-size:12px;text-align:center;padding:24px 0 32px}
  footer a{color:#3f6f8f;text-decoration:none}
  footer a:hover{text-decoration:underline}
</style>
</head>
<body>
<header><div class="wrap">
  <div class="eyebrow">Content Engine</div>
  <h1>Content Ideas</h1>
  <div class="sub">{{COUNT}} ideas ranked by signal strength</div>
</div></header>
<div class="wrap">
  <div class="how">
    Pick an idea, copy its command, paste it in the terminal.
    The engine will study the top examples, show you format + build options, and write the brief to Notion.
    &nbsp;<code>python -m src brief N</code>
  </div>
  <div class="grid">
    {{CARDS}}
  </div>
</div>
<footer>
  Content engine &nbsp;&middot;&nbsp;
  <a href="index.html">Pipeline dashboard &rarr;</a>
</footer>
<script>
function copyCmd(btn, cmd) {
  navigator.clipboard.writeText(cmd).then(() => {
    const orig = btn.textContent;
    btn.textContent = 'Copied!';
    btn.classList.add('copied');
    setTimeout(() => { btn.textContent = orig; btn.classList.remove('copied'); }, 1800);
  }).catch(() => {
    prompt('Copy this command:', cmd);
  });
}
</script>
</body>
</html>"""

"""Render a content package to a local HTML page for review before Notion delivery."""

import html
import json
import os


CLUSTER_COLOR = {
    "cold-email-gtm": "#1f6f43",
    "ai-marketing": "#2f8f6b",
    "internet-digital-marketing": "#8a7a2f",
    "productised-founder-led": "#3f6f8f",
}


def _esc(s):
    return html.escape(str(s or ""))


def _md_to_html(text):
    """Convert lightweight markdown to HTML (headings, bold, bullets, line breaks)."""
    if not text:
        return ""
    lines = text.split("\n")
    out = []
    in_ul = False
    for raw in lines:
        line = raw.rstrip()
        if line.startswith("### "):
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<h4>{_esc(line[4:])}</h4>")
        elif line.startswith("## "):
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<h3>{_esc(line[3:])}</h3>")
        elif line.startswith("# "):
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<h2>{_esc(line[2:])}</h2>")
        elif line.startswith("- ") or line.startswith("* "):
            if not in_ul:
                out.append("<ul>"); in_ul = True
            content = _inline(line[2:])
            out.append(f"<li>{content}</li>")
        elif line == "---" or line == "***":
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append("<hr>")
        elif line == "":
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append("")
        else:
            if in_ul:
                out.append("</ul>"); in_ul = False
            out.append(f"<p>{_inline(line)}</p>")
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


def _inline(text):
    """Handle **bold** inline markdown."""
    result = _esc(text)
    # bold: **...**
    import re
    result = re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", result)
    return result


def _section(title, content_html):
    if not content_html or content_html.strip() == "<p></p>":
        return ""
    return f"""<div class="section">
  <div class="section-label">{_esc(title)}</div>
  <div class="section-body">{content_html}</div>
</div>"""


def render(topic, study, package):
    cluster = topic.get("cluster", "other")
    color = CLUSTER_COLOR.get(cluster, "#7a8a99")
    label = topic.get("label", "")

    titles_html = "".join(f"<li>{_esc(t)}</li>" for t in (package.get("titles") or []))
    thumbnails_html = "".join(f"<li>{_esc(t)}</li>" for t in (package.get("thumbnail_concepts") or []))
    shorts_html = ""
    for s in (package.get("shorts_cuts") or []):
        hook = _esc(s.get("hook", ""))
        beat = _esc(s.get("source_beat", ""))
        why = _esc(s.get("why", ""))
        shorts_html += f"<div class='short-item'><div class='short-hook'>{hook}</div>"
        if beat:
            shorts_html += f"<div class='short-meta'>Clip from: {beat}</div>"
        if why:
            shorts_html += f"<div class='short-meta'>{why}</div>"
        shorts_html += "</div>"
    linkedin_html = ""
    for post in (package.get("linkedin_posts") or []):
        linkedin_html += f"<div class='li-post'>{_esc(post)}</div>"

    sections = (
        _section("Angle", f"<p><strong>{_esc(package.get('chosen_angle',''))}</strong></p><p>{_esc(package.get('angle_rationale',''))}</p>")
        + _section("Format", f"<p>{_esc(package.get('chosen_format',''))}</p>")
        + _section("Build / show on screen", f"<p>{_esc(package.get('chosen_build',''))}</p>")
        + _section("Script guide", _md_to_html(package.get("script_guide", "")))
        + _section("Title options", f"<ul>{titles_html}</ul>" if titles_html else "")
        + _section("Thumbnail concepts", f"<ul>{thumbnails_html}</ul>" if thumbnails_html else "")
        + _section("Description", _md_to_html(package.get("description", "")))
        + _section("Shorts cut-points", shorts_html)
        + _section("LinkedIn posts", linkedin_html)
    )

    return (_TEMPLATE
            .replace("{{LABEL}}", _esc(label))
            .replace("{{COLOR}}", color)
            .replace("{{CLUSTER}}", _esc(cluster))
            .replace("{{SECTIONS}}", sections))


def build_brief_page(cfg, topic_dict, study, package_dict, out_path=None):
    if out_path is None:
        out_path = os.path.join(cfg.root, "docs", "brief.html")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(render(topic_dict, study, package_dict))
    return out_path


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Brief - Content Engine</title>
<style>
  :root{--ocean:#001026;--jungle:#113a1e;--line:#e4e8ec;--muted:#6a7785;--bg:#f6f8fa;--card:#fff}
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#16202a;background:var(--bg);line-height:1.6}
  .wrap{max-width:760px;margin:0 auto;padding:0 20px 60px}
  header{background:var(--ocean);color:#fff;padding:26px 0 22px;margin-bottom:32px}
  .eyebrow{font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#7fa8c9;font-weight:600}
  header h1{font-size:22px;font-weight:700;margin-top:6px;line-height:1.35}
  .tag{display:inline-block;color:#fff;font-size:10px;font-weight:700;padding:2px 9px;border-radius:20px;text-transform:capitalize;margin-top:8px}
  .section{margin-bottom:28px}
  .section-label{font-size:11px;letter-spacing:1.2px;text-transform:uppercase;color:var(--muted);font-weight:700;margin-bottom:8px}
  .section-body{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px}
  .section-body p{margin-bottom:8px;font-size:14.5px}
  .section-body p:last-child{margin-bottom:0}
  .section-body h2{font-size:16px;font-weight:700;margin:14px 0 6px;color:var(--ocean)}
  .section-body h3{font-size:14px;font-weight:700;margin:12px 0 5px;color:#1a4030}
  .section-body h4{font-size:13px;font-weight:700;margin:10px 0 4px;color:#2d5040}
  .section-body ul{margin:6px 0 6px 18px}
  .section-body li{font-size:14px;margin-bottom:4px}
  .section-body hr{border:none;border-top:1px solid var(--line);margin:12px 0}
  .short-item{border-left:3px solid var(--jungle);padding:8px 12px;margin-bottom:10px}
  .short-hook{font-weight:700;font-size:14px;margin-bottom:3px}
  .short-meta{font-size:12px;color:var(--muted)}
  .li-post{background:#f0f4f8;border-radius:8px;padding:12px 14px;margin-bottom:12px;font-size:13.5px;white-space:pre-wrap;line-height:1.55}
  footer{color:var(--muted);font-size:12px;text-align:center;padding:24px 0;border-top:1px solid var(--line);margin-top:40px}
  footer a{color:#3f6f8f;text-decoration:none}
  footer a:hover{text-decoration:underline}
</style>
</head>
<body>
<header><div class="wrap">
  <div class="eyebrow">Content Engine &mdash; Brief</div>
  <h1>{{LABEL}}</h1>
  <span class="tag" style="background:{{COLOR}}">{{CLUSTER}}</span>
</div></header>
<div class="wrap">
  {{SECTIONS}}
</div>
<footer>
  <a href="mine.html">&larr; Back to ideas</a>
  &nbsp;&middot;&nbsp;
  <a href="index.html">Pipeline dashboard</a>
</footer>
</body>
</html>"""

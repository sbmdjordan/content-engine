"""Generate a static HTML dashboard from the Notion content DB.

A live, hostable read-only command center for the content pipeline. Queries the DB and
renders cards + charts to docs/index.html (GitHub Pages ready, also opens locally). Keys
stay server-side; no secrets land in the HTML. Metric charts light up in Phase C.
"""

import html
import json
import logging
import os

from notion_client import Client

logger = logging.getLogger(__name__)

CLUSTER_COLOR = {
    "cold-email-gtm": "#1f6f43",
    "ai-marketing": "#2f8f6b",
    "internet-digital-marketing": "#8a7a2f",
    "productised-founder-led": "#3f6f8f",
}
STATUS_ORDER = ["Idea", "Ready to record", "Recorded", "Published"]


def _val(props, name):
    p = props.get(name)
    if not p:
        return ""
    t = p.get("type")
    if t == "title":
        return "".join(x["plain_text"] for x in p["title"])
    if t == "rich_text":
        return "".join(x["plain_text"] for x in p["rich_text"])
    if t == "select":
        return p["select"]["name"] if p["select"] else ""
    if t == "number":
        return p["number"]
    if t == "url":
        return p["url"] or ""
    if t == "date":
        return p["date"]["start"] if p["date"] else ""
    return ""


def fetch_packages(token, db_id):
    client = Client(auth=token)
    out, cursor = [], None
    while True:
        kwargs = {"database_id": db_id, "page_size": 100}
        if cursor:
            kwargs["start_cursor"] = cursor
        resp = client.databases.query(**kwargs)
        for page in resp.get("results", []):
            pr = page.get("properties", {})
            out.append({
                "name": _val(pr, "Name"),
                "cluster": _val(pr, "Cluster") or "other",
                "format": _val(pr, "Format"),
                "angle": _val(pr, "Angle"),
                "outlier": _val(pr, "Outlier"),
                "source_url": _val(pr, "Source URL"),
                "status": _val(pr, "Status") or "Idea",
                "date": _val(pr, "Generated"),
                "url": page.get("url", ""),
            })
        if resp.get("has_more"):
            cursor = resp.get("next_cursor")
        else:
            break
    return out


def _esc(s):
    return html.escape(str(s or ""))


def _card(p):
    color = CLUSTER_COLOR.get(p.get("cluster"), "#7a8a99")
    outlier = f"{p['outlier']}x" if p.get("outlier") else ""
    status_cls = (str(p.get("status") or "idea").split()[0]).lower()
    meta = ""
    if p.get("format"):
        meta += f'<span class="fmt">&#9654; {_esc(p["format"])}</span>'
    if outlier:
        meta += f'<span class="out">{_esc(outlier)}</span>'
    if p.get("date"):
        meta += f'<span class="date">{_esc(p["date"])}</span>'
    return f"""<a class="card" href="{_esc(p['url'])}" target="_blank">
      <div class="card-top">
        <span class="tag" style="background:{color}">{_esc(p['cluster'])}</span>
        <span class="status status-{status_cls}">{_esc(p['status'])}</span>
      </div>
      <div class="card-title">{_esc(p['name'])}</div>
      <div class="card-angle">{_esc(p['angle'])}</div>
      <div class="card-meta">{meta}</div>
    </a>"""


def render(packages):
    by_cluster, by_status = {}, {s: 0 for s in STATUS_ORDER}
    for p in packages:
        by_cluster[p["cluster"]] = by_cluster.get(p["cluster"], 0) + 1
        by_status[p["status"]] = by_status.get(p["status"], 0) + 1

    clusters = sorted(by_cluster, key=lambda c: -by_cluster[c])
    cards_html = ""
    for c in clusters:
        items = [p for p in packages if p["cluster"] == c]
        cards_html += f'<h2 class="cluster-h"><span class="dot" style="background:{CLUSTER_COLOR.get(c, "#7a8a99")}"></span>{_esc(c)} <em>{len(items)}</em></h2>'
        cards_html += '<div class="grid">' + "".join(_card(p) for p in items) + "</div>"

    chart_data = {
        "clusterLabels": clusters,
        "clusterCounts": [by_cluster[c] for c in clusters],
        "clusterColors": [CLUSTER_COLOR.get(c, "#7a8a99") for c in clusters],
        "statusLabels": STATUS_ORDER,
        "statusCounts": [by_status.get(s, 0) for s in STATUS_ORDER],
    }
    return (_TEMPLATE
            .replace("{{TOTAL}}", str(len(packages)))
            .replace("{{CARDS}}", cards_html or '<p class="empty">No packages yet. Run the engine.</p>')
            .replace("{{CHART_DATA}}", json.dumps(chart_data)))


def build_dashboard(cfg, out_path=None):
    token = cfg.env("NOTION_TOKEN")
    db_id = cfg.env(cfg.get("notion", "database_id_env", default="NOTION_CONTENT_DB"))
    if not token or not db_id:
        raise RuntimeError("NOTION_TOKEN and the content DB id must be set in config/.env")
    packages = fetch_packages(token, db_id)
    logger.info(f"Dashboard: {len(packages)} packages from Notion")
    if out_path is None:
        out_path = os.path.join(cfg.root, "docs", "index.html")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(render(packages))
    return out_path


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Content Engine</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.5.0/dist/chart.umd.js"></script>
<style>
  :root{ --ocean:#001026; --jungle:#113a1e; --line:#e4e8ec; --muted:#6a7785; --bg:#f6f8fa; --card:#fff; }
  *{box-sizing:border-box;margin:0;padding:0}
  body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#16202a;background:var(--bg);line-height:1.5}
  .wrap{max-width:1080px;margin:0 auto;padding:0 20px}
  header{background:var(--ocean);color:#fff;padding:26px 0 22px}
  .eyebrow{font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#7fa8c9;font-weight:600}
  header h1{font-size:26px;font-weight:700;margin-top:4px}
  header .sub{color:#9fb4c7;font-size:13px;margin-top:6px}
  .charts{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:24px 0}
  .chart-card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px}
  .chart-card h3{font-size:11px;letter-spacing:1px;text-transform:uppercase;color:var(--muted);margin-bottom:12px}
  .chart-wrap{position:relative;height:200px}
  .note{background:#eef4f0;border:1px dashed #b9d2c4;border-radius:12px;padding:14px 16px;color:#3f6b54;font-size:13px;margin-bottom:24px}
  .cluster-h{font-size:14px;margin:26px 0 12px;display:flex;align-items:center;gap:8px;text-transform:capitalize}
  .cluster-h em{color:var(--muted);font-style:normal;font-weight:600;font-size:12px;background:#eef1f4;padding:1px 8px;border-radius:10px}
  .dot{width:9px;height:9px;border-radius:50%;display:inline-block}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
  .card{display:block;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:15px;text-decoration:none;color:inherit;transition:.15s}
  .card:hover{border-color:var(--jungle);box-shadow:0 4px 14px rgba(17,58,30,.08);transform:translateY(-1px)}
  .card-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:9px}
  .tag{color:#fff;font-size:10px;font-weight:700;padding:2px 9px;border-radius:20px;text-transform:capitalize}
  .status{font-size:10px;font-weight:600;color:var(--muted)}
  .status-ready{color:#a07840}.status-recorded{color:#2f6f8f}.status-published{color:#1f6f43}
  .card-title{font-weight:700;font-size:15px;margin-bottom:6px}
  .card-angle{font-size:12.5px;color:#55636f;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
  .card-meta{display:flex;gap:10px;flex-wrap:wrap;margin-top:11px;font-size:11px;color:var(--muted)}
  .card-meta .out{color:var(--jungle);font-weight:700}
  .card-meta .fmt{color:#3f6f8f;font-weight:600}
  .empty{color:var(--muted);padding:40px;text-align:center}
  footer{color:var(--muted);font-size:12px;text-align:center;padding:30px 0}
  @media(max-width:680px){.charts{grid-template-columns:1fr}}
</style>
</head>
<body>
<header><div class="wrap">
  <div class="eyebrow">Content Engine</div>
  <h1>Content Engine</h1>
  <div class="sub">{{TOTAL}} packages in the pipeline</div>
</div></header>
<div class="wrap">
  <div class="charts">
    <div class="chart-card"><h3>By cluster</h3><div class="chart-wrap"><canvas id="clusterChart"></canvas></div></div>
    <div class="chart-card"><h3>By status</h3><div class="chart-wrap"><canvas id="statusChart"></canvas></div></div>
  </div>
  <div class="note">Performance charts (views, retention, which angles and formats win) appear here once videos are published and the metrics loop is on.</div>
  {{CARDS}}
</div>
<footer>Generated by the content engine. Click any card to open the full package in Notion.</footer>
<script>
  const DATA = {{CHART_DATA}};
  new Chart(document.getElementById('clusterChart'), {
    type:'doughnut',
    data:{labels:DATA.clusterLabels, datasets:[{data:DATA.clusterCounts, backgroundColor:DATA.clusterColors, borderWidth:0}]},
    options:{plugins:{legend:{position:'right',labels:{boxWidth:12,font:{size:11}}}},cutout:'60%'}
  });
  new Chart(document.getElementById('statusChart'), {
    type:'bar',
    data:{labels:DATA.statusLabels, datasets:[{data:DATA.statusCounts, backgroundColor:'#113a1e', borderRadius:4}]},
    options:{plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,ticks:{precision:0}}}}
  });
</script>
</body>
</html>"""

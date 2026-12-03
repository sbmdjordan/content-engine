"""Classify ideas into the right cluster by their actual CONTENT (title), not the search
seed that surfaced them. Seed-inherited clusters are imprecise: a "content strategy"
search can return a Google Ads video, which would wrongly inherit content-creation.

Cheap batched pass on the study model (temperature 0 for stable, repeatable tags).
"""

import logging

from ..llm.client import extract_json

logger = logging.getLogger(__name__)

# Short, disambiguating descriptions so the model picks the right bucket.
# The channel's 12-topic list (Growth 1-6, Operations 7-8, Industry &
# context 9-11, Underlying craft 12), locked 2026-07-15. SUPERSEDES the old 14-cluster
# GTM list. AI/automation is now its own SUBJECT (systems-automation), not just a method.
_DESCRIPTIONS = {
    # -- Growth --
    "positioning-messaging": "who it's for, ICP, category design, differentiation, value proposition, brand voice/identity, messaging, copy/tone",
    "organic-content":     "content marketing and social media: YouTube, video, short-form, LinkedIn, posting, hooks, content strategy, repurposing",
    "seo":                 "organic search, keywords, backlinks, ranking on Google, and appearing in AI answers (AEO/GEO), technical/programmatic SEO",
    "paid-ads":            "paid advertising: Google Ads, Meta/Facebook/Instagram ads, PPC, LinkedIn ads, YouTube ads, ad campaigns, ad creative strategy",
    "outbound-sales":      "proactively reaching cold prospects AND running engaged deals: cold email, LinkedIn outbound, prospecting, sequences, deliverability, discovery/sales calls, qualification, demos, follow-up, closing",
    "retention-lifecycle": "onboarding and activation to first value, keeping and expanding customers, reducing churn, customer success, lifecycle",
    # -- Operations --
    "systems-automation":  "building internal tools, automating tasks, and designing repeatable processes/workflows so execution doesn't depend on the founder (no-code, automation platforms, ops systems, AI agents used to run the business)",
    "team-hiring":         "when to hire, contractor vs employee, structuring and managing a small team, leadership, delegation",
    # -- Industry & context --
    "industry-news":       "real news about B2B SaaS companies: funding rounds, investor activity, new products/features, releases",
    "company-breakdowns":  "analytical breakdowns of a real company's growth, product, or business (B2B SaaS companies, or lessons from other businesses that apply), including how X grew from Y to Z",
    "founder-interviews":  "founder-journey content and interviews, founders telling their story in their own words",
    # -- Underlying craft --
    "psychology-persuasion": "the science of why marketing/advertising works: cognitive biases, consumer psychology, persuasion principles, behavioural economics applied to ads/copy/creative",
}


def classify_titles(titles, cfg, llm, batch=40):
    """Return a list of cluster names (or None) parallel to `titles`."""
    clusters = list((cfg.get("scoring", "clusters", default={}) or {}).keys())
    desc = "\n".join(f"- {c}: {_DESCRIPTIONS.get(c, c)}" for c in clusters)
    model = cfg.get("llm", "util_model", default="claude-haiku-4-5-20251001")
    out = [None] * len(titles)

    system = (
        "You categorise YouTube video titles into exactly one marketing/GTM cluster each, "
        "by what the video is actually about. Return ONLY a JSON object mapping each number "
        "to one cluster name from the list. No prose."
    )

    for start in range(0, len(titles), batch):
        chunk = titles[start:start + batch]
        listing = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(chunk))
        user = (
            f"CLUSTERS:\n{desc}\n\n"
            "Pick the single best-fit cluster for each title by its actual subject. If unsure, choose the closest.\n\n"
            f"TITLES:\n{listing}\n\n"
            'Return JSON like {"1":"paid-ads","2":"content-creation"}'
        )
        try:
            data = extract_json(llm.generate(system, user, model=model,
                                             max_tokens=2000, temperature=0, json_mode=True))
        except Exception as e:
            logger.warning(f"classify batch {start} failed: {e}")
            continue
        for k, v in (data or {}).items():
            try:
                idx = int(k) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(chunk) and v in clusters:
                out[start + idx] = v
    return out

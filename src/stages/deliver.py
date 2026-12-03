"""Stage 5 - Deliver. Write the package to the Notion content DB and mark dedup."""

import logging

from ..notion import schema
from ..notion.client import NotionClient

logger = logging.getLogger(__name__)


def run_deliver(package, topic, study, cfg, dedup):
    token = cfg.env("NOTION_TOKEN")
    db_env = cfg.get("notion", "database_id_env", default="NOTION_CONTENT_DB")
    db_id = cfg.env(db_env)
    if not token or not db_id:
        raise RuntimeError(f"NOTION_TOKEN and {db_env} must be set in config/.env")

    field_mapping = cfg.get("notion", "field_mapping", default={}) or {}
    status_default = cfg.get("notion", "status_default", default="Idea")

    notion = NotionClient(token, db_id, field_mapping)
    record = schema.build_record(package, topic, study, status_default)
    body = schema.build_body_blocks(package, study)

    page_id = notion.create_package(record, body)
    if page_id:
        dedup.mark_topic(topic.fingerprint)
        for c in topic.members:
            dedup.mark_url(c.url)
        logger.info(f"Delivered to Notion: {page_id}")
    else:
        logger.error("Notion write failed; topic left un-marked so it can retry next run")
    return page_id

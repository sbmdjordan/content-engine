"""Notion client for the content DB. Config-driven field mapping (adapted from the
instagram-account-scraper) with explicit types + rich_text chunking + page body.
"""

import logging

from notion_client import Client

from .schema import RECORD_FIELD_TYPES, to_rich_text

logger = logging.getLogger(__name__)


class NotionClient:
    def __init__(self, token, database_id, field_mapping):
        self.client = Client(auth=token)
        self.database_id = database_id
        self.field_mapping = field_mapping
        self._verify()

    def _verify(self):
        try:
            self.client.databases.retrieve(database_id=self.database_id)
            logger.info("Connected to Notion content DB")
        except Exception as e:
            logger.error(f"Cannot reach Notion DB {self.database_id}: {e}")
            raise

    def _properties(self, record):
        props = {}
        for rec_field, notion_field in self.field_mapping.items():
            value = record.get(rec_field)
            if value is None or value == "":
                continue
            ftype = RECORD_FIELD_TYPES.get(rec_field, "rich_text")

            if ftype == "title":
                props[notion_field] = {"title": to_rich_text(value)}
            elif ftype == "rich_text":
                props[notion_field] = {"rich_text": to_rich_text(value)}
            elif ftype == "url":
                props[notion_field] = {"url": str(value)}
            elif ftype == "number":
                if isinstance(value, (int, float)):
                    props[notion_field] = {"number": value}
            elif ftype == "select":
                props[notion_field] = {"select": {"name": str(value)[:100]}}
            elif ftype == "date":
                props[notion_field] = {"date": {"start": str(value)[:10]}}
        return props

    def create_package(self, record, body_blocks):
        try:
            result = self.client.pages.create(
                parent={"database_id": self.database_id},
                properties=self._properties(record),
                children=body_blocks[:100],
            )
            page_id = result["id"]
            # Notion caps create at 100 children; append any remainder in batches.
            for i in range(100, len(body_blocks), 100):
                self.client.blocks.children.append(block_id=page_id, children=body_blocks[i:i + 100])
            return page_id
        except Exception as e:
            logger.error(f"Error creating Notion page: {e}")
            return None

    def query_by_url(self, url, url_field):
        try:
            results = self.client.databases.query(
                database_id=self.database_id,
                filter={"property": url_field, "url": {"equals": url}},
            )
            return results.get("results", [None])[0] if results.get("results") else None
        except Exception as e:
            logger.debug(f"query_by_url failed: {e}")
            return None

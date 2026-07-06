#!/usr/bin/env python3
"""
Seed Cosmos DB with demo data.

Loads veteran profiles and doctor records from backend/seed/seed_data/
and upserts them into the deployed Cosmos DB containers.

Uses DefaultAzureCredential — run with ``az login`` first.

Usage:
    python backend/seed/seed_cosmos.py
"""

import json
import os
import sys
from pathlib import Path

from azure.cosmos import CosmosClient
from azure.cosmos import exceptions as cosmos_exceptions
from azure.identity import DefaultAzureCredential

# Add project root to path for imports
_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from scripts.logging_config import setup_logging  # noqa: E402

logger = setup_logging("seed")

SEED_DATA_DIR = Path(__file__).resolve().parent / "seed_data"


def load_json(filename: str) -> list[dict]:
    """Load a JSON array from the seed_data directory."""
    filepath = SEED_DATA_DIR / filename
    with open(filepath) as fh:
        data = json.load(fh)
    size = filepath.stat().st_size
    logger.info("FILE READ: %s (%d items, %d bytes)", filepath, len(data), size)
    return data


def seed_container(
    db_client,
    container_name: str,
    items: list[dict],
    partition_key_field: str,
) -> int:
    """Upsert items into a Cosmos DB container.

    Args:
        db_client: Cosmos DB database client.
        container_name: Target container name.
        items: List of documents to upsert.
        partition_key_field: Field name used as partition key.

    Returns:
        Count of successfully upserted items.
    """
    container = db_client.get_container_client(container_name)
    success_count = 0

    for item in items:
        item_id = item.get("id", "unknown")
        try:
            container.upsert_item(body=item)
            success_count += 1
            logger.info(
                "Upserted %s/%s (partition=%s)",
                container_name,
                item_id,
                item.get(partition_key_field, "?"),
            )
        except cosmos_exceptions.CosmosHttpResponseError as exc:
            logger.error(
                "Failed to upsert %s/%s: %s (status=%d)",
                container_name,
                item_id,
                exc.message,
                exc.status_code,
            )

    logger.info(
        "Container %s: %d/%d items seeded",
        container_name,
        success_count,
        len(items),
    )
    return success_count


def main() -> None:
    """Seed all Cosmos DB containers with demo data."""
    logger.info("ENTER seed_cosmos")

    # Read endpoint from env or .env.project
    endpoint = os.environ.get("COSMOS_ENDPOINT", "")
    db_name = os.environ.get("COSMOS_DATABASE", "va-forms")

    if not endpoint:
        # Try loading from .env.project
        env_project = Path(_project_root) / ".env.project"
        if env_project.exists():
            for line in env_project.read_text().splitlines():
                line = line.strip()
                if line.startswith("COSMOS_ENDPOINT="):
                    endpoint = line.split("=", 1)[1]
                elif line.startswith("COSMOS_DATABASE="):
                    db_name = line.split("=", 1)[1]

    if not endpoint:
        logger.error("COSMOS_ENDPOINT not set. Set env var or .env.project.")
        sys.exit(1)

    logger.info("Connecting to Cosmos DB: endpoint=%s, database=%s", endpoint, db_name)

    credential = DefaultAzureCredential()
    client = CosmosClient(url=endpoint, credential=credential)
    db_client = client.get_database_client(db_name)

    # Seed veterans
    veterans = load_json("veteran_profiles.json")
    seed_container(db_client, "veterans", veterans, "username")

    # Seed doctors
    doctors = load_json("doctors.json")
    seed_container(db_client, "appointments", doctors, "doctor_id")

    logger.info("EXIT seed_cosmos: seeding complete")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Backfill official_card_number from tcgdex API

Updates the serie table's official_card_number column using cardCount.official
from the tcgdex API.

Usage:
    python scripts/backfill_official_card_count.py --dry-run
    python scripts/backfill_official_card_count.py
"""

import sys
import os
import argparse
import json
import urllib.request
import urllib.error

# Setup imports
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(script_dir, '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.database.database import create_connection

BASE_URL = "https://api.tcgdex.net/v2/fr"
SKIP_BLOCS = {"tcgp"}


def fetch_json(url):
    """Fetch JSON from a URL."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "poke-scrapper"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.URLError as e:
        print(f"  Error fetching {url}: {e}")
        return None


def main():
    parser = argparse.ArgumentParser(description="Backfill official_card_number from tcgdex API")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing to DB")
    args = parser.parse_args()

    if args.dry_run:
        print("=== DRY RUN MODE ===")
        print("No changes will be made to the database.\n")

    connection = create_connection()
    if not connection:
        print("Failed to connect to database")
        sys.exit(1)

    stats = {"updated": 0, "not_found": 0, "already_set": 0, "no_official": 0}

    try:
        cursor = connection.cursor(dictionary=True)

        # Fetch all blocs from tcgdex
        blocs = fetch_json(f"{BASE_URL}/series")
        if not blocs:
            print("Failed to fetch blocs from tcgdex")
            sys.exit(1)

        print(f"Found {len(blocs)} blocs from tcgdex API\n")

        for bloc in blocs:
            bloc_id = bloc["id"]
            if bloc_id in SKIP_BLOCS:
                print(f"Skipping bloc: {bloc_id}")
                continue

            # Fetch bloc details (includes sets with cardCount)
            bloc_data = fetch_json(f"{BASE_URL}/series/{bloc_id}")
            if not bloc_data or "sets" not in bloc_data:
                print(f"Skipping bloc {bloc_id}: no sets data")
                continue

            print(f"Processing bloc: {bloc_id} ({len(bloc_data['sets'])} sets)")

            for set_data in bloc_data["sets"]:
                set_id = set_data["id"]
                slug = f"poke-fr/{bloc_id}/{set_id}"

                card_count = set_data.get("cardCount", {})
                official = card_count.get("official")

                if official is None:
                    print(f"  {slug}: no official count in API")
                    stats["no_official"] += 1
                    continue

                # Check current DB state
                cursor.execute(
                    "SELECT id, official_card_number FROM serie WHERE slug = %s",
                    (slug,)
                )
                row = cursor.fetchone()

                if not row:
                    print(f"  {slug}: not found in DB")
                    stats["not_found"] += 1
                    continue

                if row["official_card_number"] is not None:
                    print(f"  {slug}: already set to {row['official_card_number']}")
                    stats["already_set"] += 1
                    continue

                print(f"  {slug}: setting official_card_number = {official}")

                if not args.dry_run:
                    cursor.execute(
                        "UPDATE serie SET official_card_number = %s WHERE id = %s",
                        (official, row["id"])
                    )

                stats["updated"] += 1

        if not args.dry_run:
            connection.commit()

        # Summary
        print(f"\n{'=' * 40}")
        print(f"Summary:")
        print(f"  Updated:     {stats['updated']}")
        print(f"  Already set: {stats['already_set']}")
        print(f"  Not in DB:   {stats['not_found']}")
        print(f"  No official: {stats['no_official']}")
        if args.dry_run:
            print(f"\n(dry run — no changes written)")

    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    main()

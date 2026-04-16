#!/usr/bin/env python3
"""Recover serie images from GCS bucket.

After the dev-to-prod sync nullified serie.image_uuid, this script:
1. Lists all series icon files in the GCS bucket (series/{slug}/icon.{ext})
2. Ensures each has an image row in the DB (reuses existing or creates new)
3. Links each serie to its image via serie.image_uuid
"""

import sys
import os
import re
import uuid
import argparse
from dotenv import load_dotenv
from google.cloud import storage

from src.database.database import create_connection


ICON_PATTERN = re.compile(r"^series/(.+)/icon\.(webp|png|jpg|jpeg)$")

MIME_TYPES = {
    "webp": "image/webp",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


def list_serie_icons(bucket):
    """List all series icon blobs in the bucket."""
    icons = []
    for blob in bucket.list_blobs(prefix="series/"):
        match = ICON_PATTERN.match(blob.name)
        if match:
            slug = match.group(1)
            ext = match.group(2)
            icons.append({
                "path": blob.name,
                "slug": slug,
                "mime_type": MIME_TYPES.get(ext, f"image/{ext}"),
            })
    return icons


def find_image_by_path(conn, path):
    """Return image uuid if an image row with this path exists."""
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT uuid FROM image WHERE path = %s", (path,))
        row = cursor.fetchone()
        return row[0] if row else None
    finally:
        cursor.close()


def insert_image(conn, image_uuid, path, mime_type):
    """Insert a new image row."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO image (uuid, path, mime_type) VALUES (%s, %s, %s)",
            (image_uuid, path, mime_type),
        )
        conn.commit()
    except Exception as err:
        print(f"  ERROR inserting image: {err}")
        conn.rollback()
        return False
    finally:
        cursor.close()
    return True


def find_serie_by_slug(conn, slug):
    """Return (id, image_uuid) for a serie, or None."""
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id, image_uuid FROM serie WHERE slug = %s", (slug,))
        return cursor.fetchone()
    finally:
        cursor.close()


def update_serie_image(conn, serie_id, image_uuid):
    """Set serie.image_uuid."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE serie SET image_uuid = %s WHERE id = %s",
            (image_uuid, serie_id),
        )
        conn.commit()
    except Exception as err:
        print(f"  ERROR updating serie: {err}")
        conn.rollback()
        return False
    finally:
        cursor.close()
    return True


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description="Recover serie images from GCS bucket")
    parser.add_argument("--dry-run", "-d", action="store_true", help="Preview without DB writes")
    args = parser.parse_args()

    bucket_name = os.getenv("GCS_BUCKET", "card-atticard-dev")
    credentials = os.getenv("GCS_SERVICE_ACCOUNT_KEY")

    if credentials:
        client = storage.Client.from_service_account_json(credentials)
    else:
        client = storage.Client()
    bucket = client.bucket(bucket_name)

    conn = create_connection()
    if not conn:
        print("Failed to connect to database")
        return 1

    print(f"Bucket: {bucket_name}")
    print(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE'}")
    print(f"\nListing series icons in bucket...")

    icons = list_serie_icons(bucket)
    print(f"Found {len(icons)} icon files\n")

    stats = {"updated": 0, "already_ok": 0, "image_inserted": 0, "not_found": 0, "errors": 0}

    for i, icon in enumerate(icons):
        slug = icon["slug"]
        path = icon["path"]
        mime = icon["mime_type"]

        serie = find_serie_by_slug(conn, slug)
        if not serie:
            print(f"  [{i+1}/{len(icons)}] SKIP {slug} — serie not found in DB")
            stats["not_found"] += 1
            continue

        serie_id, current_image_uuid = serie

        # Check if image row exists
        existing_uuid = find_image_by_path(conn, path)

        if current_image_uuid and existing_uuid and current_image_uuid == existing_uuid:
            print(f"  [{i+1}/{len(icons)}] OK {slug} — already linked")
            stats["already_ok"] += 1
            continue

        if args.dry_run:
            action = "reuse image" if existing_uuid else "insert image"
            print(f"  [{i+1}/{len(icons)}] DRY RUN {slug} — would {action} + update serie")
            stats["updated"] += 1
            continue

        # Ensure image row exists
        if existing_uuid:
            image_uuid = existing_uuid
        else:
            image_uuid = str(uuid.uuid4())
            if not insert_image(conn, image_uuid, path, mime):
                stats["errors"] += 1
                continue
            stats["image_inserted"] += 1

        # Link serie to image
        if update_serie_image(conn, serie_id, image_uuid):
            print(f"  [{i+1}/{len(icons)}] FIXED {slug}")
            stats["updated"] += 1
        else:
            stats["errors"] += 1

    print(f"\nSummary:")
    print(f"  Updated:        {stats['updated']}")
    print(f"  Already OK:     {stats['already_ok']}")
    print(f"  Images inserted: {stats['image_inserted']}")
    print(f"  Serie not found: {stats['not_found']}")
    print(f"  Errors:         {stats['errors']}")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

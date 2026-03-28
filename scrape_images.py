import sys
import os
import argparse
from dotenv import load_dotenv

from src.database.database import create_connection
from src.storage.gcs import GCSUploader
from src.scrapper.image_scrapper import scrape_serie_icons, scrape_card_images


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description="Scrape Pokemon card/serie images from tcgdex CDN to GCS")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Series subcommand
    series_parser = subparsers.add_parser("series", help="Scrape serie icon images")
    series_parser.add_argument("--dry-run", "-d", action="store_true", help="Preview without downloading/uploading")
    series_parser.add_argument("--force", "-f", action="store_true", help="Re-scrape even if image already set")
    series_parser.add_argument("--lang", "-l", default="fr", choices=["fr", "en", "jp"], help="Language (default: fr)")

    # Cards subcommand
    cards_parser = subparsers.add_parser("cards", help="Scrape card images (low + high res)")
    cards_parser.add_argument("--dry-run", "-d", action="store_true", help="Preview without downloading/uploading")
    cards_parser.add_argument("--force", "-f", action="store_true", help="Re-scrape even if image already set")
    cards_parser.add_argument("--lang", "-l", default="fr", choices=["fr", "en", "jp"], help="Language (default: fr)")
    cards_parser.add_argument("--series", "-s", type=str, help="Filter by serie slug (e.g. poke-fr/sv/sv01)")
    cards_parser.add_argument("--limit", "-n", type=int, help="Max number of cards to process")

    args = parser.parse_args()

    bucket = os.getenv("GCS_BUCKET", "card-atticard-dev")
    credentials = os.getenv("GCS_SERVICE_ACCOUNT_KEY")

    connection = create_connection()

    if args.dry_run:
        uploader = None
        print(f"DRY RUN mode — no uploads or DB writes")
    else:
        uploader = GCSUploader(bucket, credentials_path=credentials)
        print(f"Using GCS bucket: {bucket}")

    if args.command == "series":
        scrape_serie_icons(connection, args.lang, uploader, dry_run=args.dry_run, force=args.force)
    elif args.command == "cards":
        scrape_card_images(connection, args.lang, uploader, serie=args.series, limit=args.limit, dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    sys.exit(main())

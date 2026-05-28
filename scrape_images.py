import sys
import os
import argparse
from dotenv import load_dotenv

from src.api.graphql_client import GraphQLClient
from src.scrapper.image_scrapper import scrape_serie_icons, scrape_card_images


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description="Scrape Pokemon card/serie images from tcgdex CDN")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Series subcommand (legacy: still uses GCS uploader + DB direct)
    series_parser = subparsers.add_parser("series", help="Scrape serie icon images (legacy GCS-direct flow)")
    series_parser.add_argument("--dry-run", "-d", action="store_true", help="Preview without downloading/uploading")
    series_parser.add_argument("--force", "-f", action="store_true", help="Re-scrape even if icon already set")
    series_parser.add_argument("--lang", "-l", default="fr", choices=["fr", "en", "jp"], help="Language (default: fr)")

    # Cards subcommand (new: routes through backend admin GraphQL)
    cards_parser = subparsers.add_parser("cards", help="Scrape card images via backend GraphQL mutation")
    cards_parser.add_argument("--dry-run", "-d", action="store_true", help="Preview without calling the mutation")
    cards_parser.add_argument("--lang", "-l", default="fr", choices=["fr", "en", "jp"], help="Card language (default: fr)")
    cards_parser.add_argument("--serie", "-s", type=str, action="append",
                              help="Filter by serie slug (e.g. poke-fr/sv/sv01). Repeatable.")
    cards_parser.add_argument("--serie-id", type=str, action="append",
                              help="Filter by serie numeric ID. Repeatable.")
    cards_parser.add_argument("--limit", "-n", type=int, help="Max cards per resolution (LOW + HIGH counted separately)")

    args = parser.parse_args()

    if args.command == "series":
        from src.database.database import create_connection
        from src.storage.gcs import GCSUploader

        bucket = os.getenv("GCS_BUCKET", "card-atticard-dev")
        credentials = os.getenv("GCS_SERVICE_ACCOUNT_KEY")
        connection = create_connection()
        if args.dry_run:
            uploader = None
            print("DRY RUN mode — no uploads or DB writes")
        else:
            uploader = GCSUploader(bucket, credentials_path=credentials)
            print(f"Using GCS bucket: {bucket}")
        scrape_serie_icons(connection, args.lang, uploader, dry_run=args.dry_run, force=args.force)
        return 0

    if args.command == "cards":
        client = GraphQLClient()
        print(f"Backend: {client.url}")
        scrape_card_images(
            client=client,
            lang=args.lang,
            serie_slugs=args.serie,
            serie_ids=args.serie_id,
            limit=args.limit,
            dry_run=args.dry_run,
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())

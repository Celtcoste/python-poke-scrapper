import sys
import os
import argparse
from dotenv import load_dotenv
# Import from other folder -> Ugly
from src.database.database import create_connection
from src.scrapper.scrapper import scrap_poke_data
from src.config import setup_debug_mode


class Langs(str):
    FR = "fr"
    EN = "en"
    JP = "jp"

def main():
    # Load environment variables from .env file
    load_dotenv()

    # Setup debug mode from environment variable
    setup_debug_mode()

    # Parse command-line arguments
    parser = argparse.ArgumentParser(description='Pokemon card scraper')
    parser.add_argument('--series', '-s', type=str,
                        help='Target specific series/set ID (e.g., me02.5)')
    parser.add_argument('--dry-run', '-d', action='store_true',
                        help='Preview cards without inserting into database')
    parser.add_argument('--interactive', '-i', action='store_true',
                        help='Prompt for Pokemon identification when auto-detection fails')
    args = parser.parse_args()

    # Get target series from arg or env var
    target_series = args.series or os.getenv('TARGET_SERIES')
    dry_run = args.dry_run or os.getenv('DRY_RUN', '').lower() in ('1', 'true')
    interactive = args.interactive or os.getenv('INTERACTIVE', '').lower() in ('1', 'true')

    if target_series:
        print(f"Targeting series: {target_series}")

    connection = create_connection()
    scrap_poke_data(connection, Langs.FR, target_series=target_series, dry_run=dry_run, interactive=interactive)
    
    
if __name__ == "__main__":
    sys.exit(main())

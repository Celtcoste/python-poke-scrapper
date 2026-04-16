#!/usr/bin/env python3
"""Delete all data related to specific series from the database.

Uses the same .env connection as the scrapper.

Usage:
    python3 cleanup_serie.py me03              # Dry run (default)
    python3 cleanup_serie.py me03 --execute    # Actually delete

Matches serie slugs containing the pattern (e.g. me03 matches
poke-fr/me/me03, poke-en/me/me03, etc.)
"""

import argparse
import sys
from dotenv import load_dotenv
from src.database.database import create_connection


def cleanup_serie(conn, serie_pattern, execute=False):
    mode = "EXECUTE" if execute else "DRY RUN"
    print(f"\n{'='*60}")
    print(f"  Cleanup serie matching '%{serie_pattern}%' [{mode}]")
    print(f"{'='*60}\n")

    cursor = conn.cursor(dictionary=True)

    # Find matching series
    cursor.execute("SELECT id, slug FROM serie WHERE slug LIKE %s", (f"%{serie_pattern}%",))
    series = cursor.fetchall()

    if not series:
        print("No series found matching the pattern.")
        cursor.close()
        return

    serie_ids = [s["id"] for s in series]

    print(f"Found {len(series)} serie(s):")
    for s in series:
        print(f"  - id={s['id']} slug={s['slug']}")

    # Find matching cards
    cursor.execute(
        f"SELECT id, slug FROM card WHERE serie_id IN ({','.join(['%s'] * len(serie_ids))})",
        serie_ids,
    )
    cards = cursor.fetchall()
    card_ids = [card["id"] for card in cards]
    print(f"\nFound {len(cards)} card(s)")

    if not card_ids:
        # No cards, just delete serie + translations
        serie_ph = ','.join(['%s'] * len(serie_ids))
        delete_queries = [
            ("serie_translation", f"DELETE FROM serie_translation WHERE serie_id IN ({serie_ph})", serie_ids),
            ("serie", f"DELETE FROM serie WHERE id IN ({serie_ph})", serie_ids),
        ]
    else:
        # Count what will be deleted
        count_queries = [
            ("pokemon_card_elements", f"""
                SELECT COUNT(*) as cnt FROM pokemon_card_elements
                WHERE pokemon_card_id IN (
                    SELECT id FROM pokemon_card WHERE card_id IN ({','.join(['%s'] * len(card_ids))})
                )""", card_ids),
            ("pokemon_card", f"SELECT COUNT(*) as cnt FROM pokemon_card WHERE card_id IN ({','.join(['%s'] * len(card_ids))})", card_ids),
            ("energy_card", f"SELECT COUNT(*) as cnt FROM energy_card WHERE card_id IN ({','.join(['%s'] * len(card_ids))})", card_ids),
            ("trainer_card", f"SELECT COUNT(*) as cnt FROM trainer_card WHERE card_id IN ({','.join(['%s'] * len(card_ids))})", card_ids),
            ("card_variants", f"SELECT COUNT(*) as cnt FROM card_variants WHERE card_id IN ({','.join(['%s'] * len(card_ids))})", card_ids),
            ("card_translation", f"SELECT COUNT(*) as cnt FROM card_translation WHERE card_id IN ({','.join(['%s'] * len(card_ids))})", card_ids),
            ("card", f"SELECT COUNT(*) as cnt FROM card WHERE serie_id IN ({','.join(['%s'] * len(serie_ids))})", serie_ids),
            ("serie_translation", f"SELECT COUNT(*) as cnt FROM serie_translation WHERE serie_id IN ({','.join(['%s'] * len(serie_ids))})", serie_ids),
            ("serie", f"SELECT COUNT(*) as cnt FROM serie WHERE id IN ({','.join(['%s'] * len(serie_ids))})", serie_ids),
        ]

        print("\nRows to delete:")
        for table, query, params in count_queries:
            cursor.execute(query, params)
            cnt = cursor.fetchone()["cnt"]
            print(f"  {table}: {cnt}")

        # Build deletion queries (children first)
        # PXC strict mode prohibits DELETE on tables without a primary key
        # using subqueries. Use DELETE ... USING ... JOIN for keyless tables
        # (pokemon_card_elements, card_variants).
        card_ph = ','.join(['%s'] * len(card_ids))
        serie_ph = ','.join(['%s'] * len(serie_ids))

        delete_queries = [
            (
                "pokemon_card_elements",
                f"DELETE pce FROM pokemon_card_elements pce "
                f"INNER JOIN pokemon_card pc ON pce.pokemon_card_id = pc.id "
                f"WHERE pc.card_id IN ({card_ph})",
                card_ids,
            ),
            ("pokemon_card", f"DELETE FROM pokemon_card WHERE card_id IN ({card_ph})", card_ids),
            ("energy_card", f"DELETE FROM energy_card WHERE card_id IN ({card_ph})", card_ids),
            ("trainer_card", f"DELETE FROM trainer_card WHERE card_id IN ({card_ph})", card_ids),
            (
                "card_variants",
                f"DELETE cv FROM card_variants cv "
                f"INNER JOIN card c ON cv.card_id = c.id "
                f"WHERE c.serie_id IN ({serie_ph})",
                serie_ids,
            ),
            ("card_translation", f"DELETE FROM card_translation WHERE card_id IN ({card_ph})", card_ids),
            ("card", f"DELETE FROM card WHERE serie_id IN ({serie_ph})", serie_ids),
            ("serie_translation", f"DELETE FROM serie_translation WHERE serie_id IN ({serie_ph})", serie_ids),
            ("serie", f"DELETE FROM serie WHERE id IN ({serie_ph})", serie_ids),
        ]

    if not execute:
        print(f"\n--- DRY RUN --- No data was deleted.")
        print(f"Run with --execute to delete.")
        cursor.close()
        return

    # Execute deletions
    print("\nDeleting...")
    cursor.execute("SET FOREIGN_KEY_CHECKS=0")

    for table, sql, params in delete_queries:
        cursor.execute(sql, params)
        print(f"  {table}: {cursor.rowcount} rows deleted")

    cursor.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    cursor.close()
    print("\nCleanup complete.")


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="Delete all data related to specific series from the database.",
    )
    parser.add_argument(
        "serie", help="Serie slug pattern to match (e.g. 'me03' matches poke-fr/me/me03)",
    )
    parser.add_argument(
        "--execute", action="store_true",
        help="Actually delete data (default is dry run)",
    )
    args = parser.parse_args()

    conn = create_connection()
    if not conn:
        print("Failed to connect to database.")
        sys.exit(1)

    try:
        cleanup_serie(conn, args.serie, execute=args.execute)
    except Exception as e:
        conn.rollback()
        print(f"\nCleanup FAILED, rolled back: {e}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()

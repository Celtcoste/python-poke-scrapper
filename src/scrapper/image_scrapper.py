import requests
import time

from ..database.image import (
    Image, insert_image,
    get_series_needing_images, get_all_series_with_images,
    get_cards_needing_images, get_all_cards_with_images,
    update_serie_translation_image,
    update_card_translation_image_low, update_card_translation_image_high,
)


def slug_to_cdn_base(slug):
    """Convert DB slug to tcgdex CDN base URL.

    Serie slug: poke-fr/sv/sv01 -> https://assets.tcgdex.net/fr/sv/sv01
    Card slug:  poke-fr/sv/sv01/001 -> https://assets.tcgdex.net/fr/sv/sv01/001
    """
    parts = slug.split("/", 1)
    if len(parts) < 2:
        return None
    tcg_prefix = parts[0]  # e.g. poke-fr
    rest = parts[1]        # e.g. sv/sv01 or sv/sv01/001
    lang = tcg_prefix.replace("poke-", "")  # fr, en, jp
    return f"https://assets.tcgdex.net/{lang}/{rest}"


def slug_to_univ_cdn_base(slug):
    """Convert DB slug to tcgdex CDN base URL with 'univ' prefix (language-agnostic).

    Serie slug: poke-fr/sv/sv01 -> https://assets.tcgdex.net/univ/sv/sv01
    """
    parts = slug.split("/", 1)
    if len(parts) < 2:
        return None
    rest = parts[1]  # sv/sv01
    return f"https://assets.tcgdex.net/univ/{rest}"


def download_image(url):
    """Download image bytes from URL. Returns bytes or None."""
    try:
        resp = requests.get(url, timeout=30)
        if resp.status_code == 200:
            return resp.content
        else:
            print(f"  HTTP {resp.status_code} for {url}")
            return None
    except requests.RequestException as e:
        print(f"  Download error for {url}: {e}")
        return None


def download_image_multi_ext(base_url, name, extensions=("webp", "png")):
    """Try downloading image with multiple extensions, return (bytes, ext) or (None, None)."""
    for ext in extensions:
        url = f"{base_url}/{name}.{ext}"
        data = download_image(url)
        if data:
            return data, ext
    return None, None


def scrape_serie_icons(conn, lang, uploader, dry_run=False, force=False):
    """Scrape serie icon images from tcgdex CDN and upload to GCS."""
    from ..scrapper.scrapper import language_ids
    lang_id = language_ids[lang]

    if force:
        series = get_all_series_with_images(conn, lang_id)
    else:
        series = get_series_needing_images(conn, lang_id)

    print(f"\nSerie icons to process: {len(series)}")
    if not series:
        print("Nothing to do.")
        return

    success = 0
    skipped = 0
    failed = 0

    for i, serie in enumerate(series):
        slug = serie["slug"]
        cdn_base_univ = slug_to_univ_cdn_base(slug)
        if not cdn_base_univ:
            print(f"  [{i+1}/{len(series)}] SKIP invalid slug: {slug}")
            skipped += 1
            continue

        if dry_run:
            print(f"  [{i+1}/{len(series)}] DRY RUN: {slug} -> {cdn_base_univ}/symbol.webp -> gs://series/{slug}/icon.webp")
            continue

        print(f"  [{i+1}/{len(series)}] {slug}...", end=" ", flush=True)

        data, ext = download_image_multi_ext(cdn_base_univ, "symbol")
        if not data:
            failed += 1
            continue

        mime = f"image/{ext}"
        gcs_path = f"series/{slug}/icon.{ext}"
        uploader.upload_from_bytes(data, gcs_path, content_type=mime)
        image_uuid = insert_image(conn, Image(gcs_path, mime))
        if image_uuid:
            update_serie_translation_image(conn, serie["id"], image_uuid)
            print(f"OK ({len(data)} bytes)")
            success += 1
        else:
            print("FAIL (db insert)")
            failed += 1

        time.sleep(1.0)

    print(f"\nSerie icons summary: {success} OK, {failed} failed, {skipped} skipped")


def scrape_card_images(conn, lang, uploader, serie=None, limit=None, dry_run=False, force=False):
    """Scrape card images (low + high res) from tcgdex CDN and upload to GCS."""
    from ..scrapper.scrapper import language_ids
    lang_id = language_ids[lang]

    if force:
        cards = get_all_cards_with_images(conn, lang_id, serie_slug=serie, limit=limit)
    else:
        cards = get_cards_needing_images(conn, lang_id, serie_slug=serie, limit=limit)

    print(f"\nCards to process: {len(cards)}")
    if not cards:
        print("Nothing to do.")
        return

    success = 0
    skipped = 0
    failed = 0

    for i, card in enumerate(cards):
        slug = card["slug"]
        cdn_base = slug_to_cdn_base(slug)
        if not cdn_base:
            print(f"  [{i+1}/{len(cards)}] SKIP invalid slug: {slug}")
            skipped += 1
            continue

        if dry_run:
            needs_low = card["image_uuid"] is None
            needs_high = card["image_high_uuid"] is None
            parts = []
            if needs_low:
                parts.append("low")
            if needs_high:
                parts.append("high")
            print(f"  [{i+1}/{len(cards)}] DRY RUN: {slug} -> needs: {', '.join(parts)}")
            continue

        print(f"  [{i+1}/{len(cards)}] {slug}...", end=" ", flush=True)
        card_ok = True

        # Low resolution
        if card["image_uuid"] is None:
            low_url = f"{cdn_base}/low.webp"
            low_gcs = f"cards/{slug}/low.webp"
            low_data = download_image(low_url)
            if low_data:
                uploader.upload_from_bytes(low_data, low_gcs, content_type="image/webp")
                low_uuid = insert_image(conn, Image(low_gcs, "image/webp"))
                if low_uuid:
                    update_card_translation_image_low(conn, card["id"], low_uuid)
                else:
                    card_ok = False
            else:
                card_ok = False

        # High resolution
        if card["image_high_uuid"] is None:
            high_url = f"{cdn_base}/high.webp"
            high_gcs = f"cards/{slug}/high.webp"
            high_data = download_image(high_url)
            if high_data:
                uploader.upload_from_bytes(high_data, high_gcs, content_type="image/webp")
                high_uuid = insert_image(conn, Image(high_gcs, "image/webp"))
                if high_uuid:
                    update_card_translation_image_high(conn, card["id"], high_uuid)
                else:
                    card_ok = False
            else:
                card_ok = False

        if card_ok:
            print("OK")
            success += 1
        else:
            print("PARTIAL/FAIL")
            failed += 1

        time.sleep(2.0)

    print(f"\nCard images summary: {success} OK, {failed} failed, {skipped} skipped")

import requests
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..api.graphql_client import GraphQLClient, GraphQLError
from ..api.queries import (
    ALL_SERIES_QUERY,
    CARDS_WITH_MISSING_IMAGES_QUERY,
    UPLOAD_CARD_IMAGE_FROM_URL_MUTATION,
)
from ..database.image import (
    Image, insert_image,
    get_series_needing_images, get_all_series_with_images,
    update_serie_image,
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
    rest = parts[1]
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
    """Scrape serie icon images from tcgdex CDN and upload to GCS.

    NOTE: legacy GCS-direct flow. Not migrated to backend mutation yet.
    """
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
            update_serie_image(conn, serie["id"], image_uuid)
            print(f"OK ({len(data)} bytes)")
            success += 1
        else:
            print("FAIL (db insert)")
            failed += 1

        time.sleep(1.0)

    print(f"\nSerie icons summary: {success} OK, {failed} failed, {skipped} skipped")


def _is_valid_image_url(url):
    """HEAD-check that the URL returns an image content-type (not HTML 404)."""
    try:
        resp = requests.head(url, timeout=10, allow_redirects=True)
        if resp.status_code != 200:
            return False
        content_type = resp.headers.get("Content-Type", "")
        return content_type.startswith("image/")
    except requests.RequestException:
        return False


def resolve_serie_slugs(client, slugs, lang):
    """Resolve serie slugs to numeric IDs via the admin blocs GraphQL query.

    Uses `blocsAdmin` (no language filter) and matches purely on slug — the slug
    already encodes the language (`poke-fr/...`), and the integer `tcg_language`
    IDs are not stable across environments.
    """
    del lang  # kept for caller compatibility; slug carries the language

    data = client.execute(ALL_SERIES_QUERY)
    slug_to_id = {}
    for bloc in data.get("blocsAdmin") or []:
        for serie in bloc.get("series") or []:
            slug_to_id[serie["slug"]] = serie["id"]

    resolved = []
    for slug in slugs:
        if slug in slug_to_id:
            resolved.append(slug_to_id[slug])
        else:
            print(f"WARNING: serie slug '{slug}' not found, skipping")
    return resolved


def scrape_card_images(client=None, lang="fr", serie_slugs=None, serie_ids=None, limit=None, dry_run=False, workers=5):
    """Scrape card images via the backend admin GraphQL mutation.

    Uses concurrent workers for throughput. Each worker HEAD-checks the TCGDex
    URL then calls `uploadCardImageFromURL`. Never overwrites: relies on the
    query's NULL-only filter.

    Accepts --serie (slugs) and/or --serie-id (numeric IDs). Both are merged.
    """
    if client is None:
        client = GraphQLClient()

    requested_filter = bool(serie_slugs) or bool(serie_ids)
    resolved_ids = list(serie_ids or [])
    if serie_slugs:
        slug_ids = resolve_serie_slugs(client, serie_slugs, lang)
        resolved_ids.extend(slug_ids)
    if requested_filter and not resolved_ids:
        raise SystemExit(
            "ERROR: --serie/--serie-id was specified but none of the requested series "
            "resolved against the backend. Refusing to scan the entire catalog. "
            "Check the slug exists in the target DB (it must match a row in `set`/`bloc` "
            "for the env your backend points at)."
        )
    serie_ids = resolved_ids or None

    lang_prefix = f"poke-{lang}"
    page_size = 100

    for resolution in ("LOW", "HIGH"):
        print(f"\n=== Resolution: {resolution} ===")

        cards = list(_paginate_cards_needing(client, resolution, serie_ids, limit, page_size))
        cards = [c for c in cards if c.get("slug", "").startswith(lang_prefix)]

        print(f"Cards needing {resolution.lower()} ({lang}): {len(cards)}")
        if not cards:
            continue

        if dry_run:
            for i, card in enumerate(cards, 1):
                slug = card["slug"]
                cdn_base = slug_to_cdn_base(slug)
                url = f"{cdn_base}/{resolution.lower()}.webp" if cdn_base else "???"
                print(f"  [{i}/{len(cards)}] DRY: id={card['id']} {slug} <- {url}")
            continue

        lock = threading.Lock()
        counters = {"success": 0, "failed": 0, "skipped": 0}
        total = len(cards)

        def _process_card(i, card):
            slug = card["slug"]
            cdn_base = slug_to_cdn_base(slug)
            if not cdn_base:
                with lock:
                    counters["skipped"] += 1
                    print(f"  [{i}/{total}] SKIP invalid slug: {slug}")
                return

            url = f"{cdn_base}/{resolution.lower()}.webp"

            if not _is_valid_image_url(url):
                with lock:
                    counters["skipped"] += 1
                    print(f"  [{i}/{total}] {slug} SKIP (not an image)")
                return

            try:
                client.execute(UPLOAD_CARD_IMAGE_FROM_URL_MUTATION, {
                    "cardID": card["id"],
                    "url": url,
                    "resolution": resolution,
                })
                with lock:
                    counters["success"] += 1
                    print(f"  [{i}/{total}] {slug} OK")
            except (GraphQLError, requests.RequestException) as e:
                with lock:
                    counters["failed"] += 1
                    print(f"  [{i}/{total}] {slug} FAIL ({e})")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_process_card, i, card): card for i, card in enumerate(cards, 1)}
            for future in as_completed(futures):
                future.result()

        print(f"\n{resolution} summary: {counters['success']} OK, {counters['failed']} failed, {counters['skipped']} skipped")


def _paginate_cards_needing(client, resolution, serie_ids, limit, page_size):
    """Yield {id, slug} dicts from cardsWithMissingImages until exhausted or limit hit."""
    after = None
    yielded = 0
    while True:
        first = page_size
        if limit is not None:
            remaining = limit - yielded
            if remaining <= 0:
                return
            first = min(page_size, remaining)

        data = client.execute(CARDS_WITH_MISSING_IMAGES_QUERY, {
            "first": first,
            "after": after,
            "serieIDs": serie_ids,
            "resolution": resolution,
        })
        conn = data.get("cardsWithMissingImages") or {}
        edges = conn.get("edges") or []
        if not edges:
            return

        for edge in edges:
            node = edge.get("node")
            if node and node.get("id") and node.get("slug"):
                yield node
                yielded += 1
                if limit is not None and yielded >= limit:
                    return

        page_info = conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            return
        after = page_info.get("endCursor")

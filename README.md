# poke-scrapper
Scrap pokemon TCG to insert into mysql Database

We based our scrapping on the API https://tcgdex.dev/

## Requirements: 
- Python 3.X
- python-dotenv (`python3 -m pip install python-dotenv`)
- mysql-connector (`python3 -m pip install mysql-connector-python`)
- requests (`python3 -m pip install requests`)
- bs4 (`python3 -m pip install bs4`)
- google-cloud-storage (`python3 -m pip install google-cloud-storage`)

## Resources:

## Actual tools:

## Work in progress tool:

## Future tool:

## Known issues:

If installing package by pip and getting this error `error: externally-managed-environment`
Then use this flag: `--break-system-packages`

Or manage in venv env:

`python3 -m venv ./venv`
`source ./venv/bin/activate`

And then install dependencies

## Image scraping

Two flows live under `scrape_images.py`:

### `cards` — French card images via backend GraphQL (current)

Routes through the backend admin mutation `uploadCardImageFromURL`. The backend handles bucket upload + `atticardex_image` record + linkage to `card.image_uuid`/`image_high_uuid`. The script never touches the bucket or DB directly — it just orchestrates.

It only ADDs images for cards where the resolution is currently NULL (enforced by the `cardsWithMissingImages` query). There is no `--force`.

Configure `.env` (loaded automatically via `python-dotenv`):

```dotenv
BACKEND_URL=http://localhost:8080/query
BACKEND_ADMIN_TOKEN=<paste token here>
```

Refresh the token with `make token` in go-backend when it expires.

```bash
# 1. Run go-backend locally (separate shell)
(cd ../atticard-ai-context/go-backend && make run-local)

# 2. Dry-run (lists what would be scraped)
python scrape_images.py cards --lang fr --limit 5 --dry-run

# 3. Real run — all French cards missing low or high
python scrape_images.py cards --lang fr

# Filter by serie slug(s)
python scrape_images.py cards --lang fr --serie poke-fr/sv/sv01
python scrape_images.py cards --lang fr --serie poke-fr/sv/sv01 --serie poke-fr/sv/sv02
```

### `series` — serie icons (legacy, GCS-direct)

Still uploads icons straight to GCS and writes to the DB itself. Not migrated to the backend mutation yet.

```bash
python scrape_images.py series --lang fr --dry-run
python scrape_images.py series --lang fr
```

## TODO

Manage Sachanobi -> amphinobi
Manage de la team Aqua/Magma
Manage de Hisui, ....
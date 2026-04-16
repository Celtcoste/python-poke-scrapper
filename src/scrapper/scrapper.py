import requests
import time
import re
from enum import Enum
from ..utils.logger import debug, info, error

from ..database.bloc import Bloc, BlocTranslation, insert_bloc_translation, insert_bloc, get_tcg_language_id_by_slug
from ..database.set import Set, SetTranslation, insert_set_translation, insert_set, get_set_id_by_slug, get_set_counts
from ..database.illustrator import Illustrator, insert_illustrator
from ..database.card import Card, PokemonCard, insert_card, insert_card_translation, insert_energy_card, insert_trainer_card, insert_pokemon_card, insert_pokemon_card_element, insert_card_variant, get_card_id, check_energy_card, check_trainer_card, check_pokemon_card
from ..database.category import get_category_id_by_name
from ..database.rarity import get_rarity_id_by_name
from ..database.pokemon import insert_pokemon_if_not_exist, get_pokemon_id_by_name

def fetch_data(url):
    response = requests.get(url)
    if response.status_code == 200:
        return response.json()
    else:
        error("Failed to fetch data from %s", url)
        return None

def clean_pokemon_name(card_name: str) -> str:
    """
    Extract base pokemon name from card name by removing variant prefixes and suffixes.
    Handles prefixes: Méga-, M-, M (Mega evolutions)
    Handles suffixes: -ex, -EX, -GX, ex, EX, GX, V, VMAX, VSTAR, X, Y, etc.
    """
    # First, remove Mega/M prefixes
    # Matches: "Méga-", "Mega-", "M-", "M " at the start of the name
    prefix_pattern = r'^(Méga[\s\-]|Mega[\s\-]|M[\s\-])'
    cleaned_name = re.sub(prefix_pattern, '', card_name, flags=re.IGNORECASE).strip()

    # Then, remove variant suffixes
    # Matches: -ex, -EX, -GX, ex, EX, GX, V, VMAX, VSTAR, BREAK, Prism Star, etc.
    suffix_pattern = r'[\s\-]*(ex|EX|GX|V|VMAX|VSTAR|BREAK|Prism[\s\-]?Star|☆|★).*$'
    cleaned_name = re.sub(suffix_pattern, '', cleaned_name).strip()

    # Finally, remove single-letter variant indicators (X, Y, etc.) at the end
    # Matches: " X", " Y", "-X", "-Y" at the end of the name
    # Common for Mega evolutions like "Charizard X" or "Mewtwo Y"
    variant_letter_pattern = r'[\s\-]+[XY]$'
    cleaned_name = re.sub(variant_letter_pattern, '', cleaned_name, flags=re.IGNORECASE).strip()

    debug("Cleaned pokemon name: '%s' -> '%s'", card_name, cleaned_name)
    return cleaned_name


def prompt_pokemon_identification(card_name: str, cleaned_name: str, connection, lang_id: int):
    """Prompt user to identify a Pokemon when auto-detection fails"""
    print(f"\n⚠ Cannot identify Pokemon for card: '{card_name}'")
    print(f"  Cleaned name: '{cleaned_name}'")
    print("  Enter Pokemon name, dex ID (number), or press Enter to skip:")

    user_input = input("  > ").strip()

    if not user_input:
        return None  # Skip this card

    # Check if input is a number (dex ID)
    if user_input.isdigit():
        return int(user_input)

    # Try to find Pokemon by the entered name
    dex_id = get_pokemon_id_by_name(connection, user_input, lang_id)
    if dex_id and dex_id != 0:
        return dex_id

    # Name not found, ask if they want to enter dex ID directly
    print(f"  Pokemon '{user_input}' not found in database.")
    print("  Enter dex ID (number) or press Enter to skip:")
    dex_input = input("  > ").strip()

    if dex_input.isdigit():
        return int(dex_input)

    return None  # Skip


language_ids = {
    "fr": 1,
    "en": 2,
    "jp": 3
}
    
tcg_language_ids = {
    "fr": "poke-fr",
    "en": "poke-en",
    "jp": "poke-jp"
}

api_langs = {
    "fr": "fr",
    "en": "en",
    "jp": "ja"
}

category_enum = {
    "category-energy",
    "category-pokemon",
    "category-trainer"
}

# Dynamic category ID mapping - will be populated at runtime
CATEGORY_IDS = {}

def get_category_ids_mapping(connection):
    """Get the actual category IDs from database"""
    global CATEGORY_IDS
    if not CATEGORY_IDS:  # Only load once
        cursor = connection.cursor()
        try:
            cursor.execute("""
                SELECT c.slug, c.id 
                FROM category c 
                ORDER BY c.id
            """)
            categories = cursor.fetchall()
            debug("Found categories in database: %s", categories)
            
            # Map category slugs to IDs
            for slug, cat_id in categories:
                if 'energy' in slug.lower():
                    CATEGORY_IDS['ENERGY'] = cat_id
                elif 'pokemon' in slug.lower():
                    CATEGORY_IDS['POKEMON'] = cat_id
                elif 'trainer' in slug.lower():
                    CATEGORY_IDS['TRAINER'] = cat_id
            
            debug("Category ID mapping: %s", CATEGORY_IDS)
                    
        except Exception as err:
            error("Error loading category IDs: %s", err)
        finally:
            cursor.close()
    
    return CATEGORY_IDS

# Legacy enum for backward compatibility
class Category(Enum):
    ENERGY = "category-energy"
    POKEMON = "category-pokemon"
    TRAINER = "category-trainer"
    
category_id_table_name= {
    Category.ENERGY: "energy_card",
    Category.POKEMON: "pokemon_card",
    Category.TRAINER: "trainer_card"
}


def scrap_poke_data(connection, lang: str, target_series: str = None, dry_run: bool = False, interactive: bool = False):
    # Load category IDs from database
    category_ids = get_category_ids_mapping(connection)

    # Dry run tracking
    if dry_run:
        print("\n=== DRY RUN MODE ===")
        print("No changes will be made to the database.\n")
    total_new_cards = 0

    base_url = f"https://api.tcgdex.net/v2/{api_langs[lang]}"
    blocs_url = f"{base_url}/series"
    sets_url = f"{base_url}/sets"
    cards_url = f"{base_url}/cards"

    # Get bloc list
    blocs_data = fetch_data(blocs_url)
    debug("Blocs data: %s", blocs_data)
    if blocs_data:
        for bloc_position, bloc_data in enumerate(blocs_data, 1):
            if bloc_data["id"] == "tcgp":
                debug("Skipping bloc: %s", bloc_data["id"])
                continue

            # Fetch sets data (reused for target_series check and processing)
            sets_data = fetch_data(f"{blocs_url}/{bloc_data['id']}")

            # If targeting a specific series, check if this bloc contains it
            if target_series:
                if sets_data:
                    set_ids = [s['id'] for s in sets_data.get('sets', [])]
                    if target_series not in set_ids:
                        debug("Skipping bloc %s - target series %s not found", bloc_data["id"], target_series)
                        continue
                else:
                    debug("Skipping bloc %s - could not fetch sets", bloc_data["id"])
                    continue

            info("Scrapping bloc: %s", bloc_data["id"])

            # Create bloc slug in the format: poke-fr/sv
            bloc_slug = f"{tcg_language_ids[lang]}/{bloc_data['id']}"
            bloc_id = None

            if not dry_run:
                # Get the actual tcg_language_id (integer) from database
                tcg_lang_id = get_tcg_language_id_by_slug(connection, tcg_language_ids[lang])
                if tcg_lang_id is None:
                    error("TCG Language ID not found for slug: %s", tcg_language_ids[lang])
                    continue

                debug("Creating bloc with slug: '%s' and tcg_language_id: %s", bloc_slug, tcg_lang_id)
                # Create the bloc (id, set_number, position, tcg_id)
                bloc_id = insert_bloc(connection, Bloc(bloc_slug, 1, bloc_position, tcg_lang_id))

                if bloc_id is None:
                    error("Failed to create bloc '%s'. Skipping...", bloc_slug)
                    continue

                # Add the translation bloc
                translation_slug = f"{bloc_slug}/translation/{api_langs[lang]}"
                insert_bloc_translation(connection, BlocTranslation(translation_slug, bloc_id, bloc_data["name"], "", language_ids[lang]))

            # Process the sets
            if sets_data:
                for set_position, set_data in enumerate(sets_data["sets"], 1):
                    # Skip if not the target series
                    if target_series and set_data['id'] != target_series:
                        debug("Skipping set %s - not target series %s", set_data['id'], target_series)
                        continue

                    # Create set slug in the format: poke-fr/sv/sv1 (using bloc slug + clean set id)
                    set_slug = f"{bloc_slug}/{set_data['id']}"
                    set_id = None

                    # Track cards for dry run
                    cards_to_add = []

                    # Check if set exists and would be updated (works in both dry-run and normal mode)
                    existing_set_id = get_set_id_by_slug(connection, set_slug)
                    if existing_set_id is not None and dry_run:
                        scraped_total = set_data["cardCount"]["total"]
                        scraped_official = set_data["cardCount"].get("official")
                        db_card_number, db_official_card_number = get_set_counts(connection, existing_set_id)

                        # Report card_number
                        if db_card_number is None and scraped_total is not None:
                            print(f"  [update] Set '{set_data['id']}' (id={existing_set_id}): card_number NULL → {scraped_total}")
                        elif db_card_number != scraped_total:
                            print(f"  [skip] Set '{set_data['id']}' (id={existing_set_id}): card_number {db_card_number} ≠ scraped {scraped_total} (kept, already set)")

                        # Report official_card_number
                        if db_official_card_number is None and scraped_official is not None:
                            print(f"  [update] Set '{set_data['id']}' (id={existing_set_id}): official_card_number NULL → {scraped_official}")
                        elif db_official_card_number != scraped_official:
                            print(f"  [skip] Set '{set_data['id']}' (id={existing_set_id}): official_card_number {db_official_card_number} ≠ scraped {scraped_official} (kept, already set)")

                    if not dry_run:
                        # Insert the sets
                        debug("Creating set with slug: '%s' and bloc_id: %s", set_slug, bloc_id)
                        set_id = insert_set(connection, Set(set_slug, set_data["cardCount"]["total"], set_position, bloc_id, set_data["cardCount"].get("official")))

                        if set_id is None:
                            error("Failed to create set '%s'. Skipping...", set_slug)
                            continue

                        # Add translation set
                        set_translation_slug = f"{set_slug}/translation/{api_langs[lang]}"
                        insert_set_translation(connection, SetTranslation(set_translation_slug, set_id, set_data["name"], "", language_ids[lang]))

                    # Fetch the set cards
                    set_cards_data = fetch_data(f"{sets_url}/{set_data['id']}")
                    if not set_cards_data or "cards" not in set_cards_data:
                        error("Failed to fetch cards for set '%s'", set_data['id'])
                        continue

                    for card_position, card_global_data in enumerate(set_cards_data["cards"]):
                        # Create card slug in the format: set_slug/card_localId (with cleaned format)
                        card_slug = f"{set_slug}/{card_global_data['localId']}"

                        debug("Processing card with slug: '%s' (position: %s)", card_slug, card_global_data['localId'])
                        exist = get_card_id(connection, card_slug)
                        if exist != 0:
                            if check_pokemon_card(connection, exist) != 0 or check_energy_card(connection, exist) != 0 or check_trainer_card(connection, exist) != 0:
                                debug("Already scrapped Card: %s - %s", card_global_data["id"], card_global_data["name"])
                                continue

                        # In dry run mode, collect card info and skip database operations
                        if dry_run:
                            cards_to_add.append({
                                'id': card_global_data['id'],
                                'name': card_global_data['name'],
                                'localId': card_global_data['localId']
                            })
                            continue
                        # Fetch the card data
                        card_data = fetch_data(f"{cards_url}/{card_global_data["id"]}")
                        if card_data == None:
                            continue
                        debug("Card data: %s", card_data)
                        
                        # Add or get the illustrator id
                        if card_data.get("illustrator"):
                            id_illustrator = insert_illustrator(connection, Illustrator(card_data["illustrator"]))
                        else:
                            id_illustrator = insert_illustrator(connection, Illustrator("Unknown"))
                        # Get the category id
                        id_category = get_category_id_by_name(connection, card_data["category"])
                        # Get the rarity id (with auto-create enabled)
                        id_rarity = get_rarity_id_by_name(connection, card_data["rarity"], language_ids[lang], auto_create=True)

                        # Validate required foreign keys before insert
                        if id_category == 0 or id_category is None:
                            error("Invalid category_id for card '%s'. Category: '%s'. Skipping...", card_slug, card_data["category"])
                            continue

                        if id_rarity == 0 or id_rarity is None:
                            error("Invalid rarity_id for card '%s'. Rarity: '%s'. Skipping...", card_slug, card_data["rarity"])
                            continue

                        # Insert the card (use cleaned position format)
                        card_id = insert_card(connection, Card(card_slug, card_data["localId"], id_category, id_rarity, set_id, id_illustrator))

                        if card_id is None:
                            error("Failed to create card '%s'. Skipping...", card_slug)
                            error("Card data received from API: %s", card_data)
                            error("Card object details: slug='%s', position='%s', category_id=%s, rarity_id=%s, set_id=%s, illustrator_id=%s",
                                  card_slug, card_data["localId"], id_category, id_rarity, set_id, id_illustrator)
                            continue
                            
                        # Add card translation
                        if card_data.get("description"):
                            description = card_data["description"]
                        elif card_data.get("effect"):
                            description = card_data["effect"]
                        else:
                            description = None
                        card_translation_slug = f"{card_slug}/translation/{api_langs[lang]}"
                        translation_id = insert_card_translation(connection, card_translation_slug, card_id, language_ids[lang], card_data["name"], description)
                        
                        if translation_id is None:
                            error("Failed to create card translation for card_id=%s", card_id)
                            error("Card translation data: slug='%s', name='%s', description='%s', language_id=%s", 
                                  card_translation_slug, card_data["name"], description, language_ids[lang])
                            error("Original card data: %s", card_data)
                        
                        # Insert the card type
                        debug("Processing card type with category ID: %s", id_category)
                        debug("Available category IDs: %s", CATEGORY_IDS)
                        
                        if id_category == CATEGORY_IDS.get('ENERGY', -1):
                            energy_card_slug = f"{card_slug}/energy"
                            energy_result = insert_energy_card(connection, energy_card_slug, card_id, card_data["name"], language_ids[lang])
                            if energy_result is None:
                                error("Failed to create energy card for card_id=%s", card_id)
                                error("Energy card data: slug='%s', energy_type='%s'", energy_card_slug, card_data["name"])
                                error("Original card data: %s", card_data)
                        elif id_category == CATEGORY_IDS.get('TRAINER', -1):
                            trainer_card_slug = f"{card_slug}/trainer"
                            trainer_result = insert_trainer_card(connection, trainer_card_slug, card_id)
                            if trainer_result is None:
                                error("Failed to create trainer card for card_id=%s", card_id)
                                error("Trainer card data: slug='%s'", trainer_card_slug)
                                error("Original card data: %s", card_data)
                        elif id_category == CATEGORY_IDS.get('POKEMON', -1):
                            # Use regex-based name cleaning instead of fragile string splitting
                            real_pokemon_name = clean_pokemon_name(card_data["name"])
                            if card_data.get("dexId"):
                                # Insert pokemon if not exists
                                # Clean the slug format for pokemon translation
                                pokemon_slug = f"{lang}/pokemon/{card_data['dexId'][0]}"
                                pokemon_id = insert_pokemon_if_not_exist(connection, card_data["dexId"][0], pokemon_slug, real_pokemon_name, language_ids[lang])
                                if pokemon_id is None:
                                    error("Failed to create pokemon for dex_id=%s", card_data["dexId"][0])
                                    error("Pokemon data: slug='%s', name='%s'", pokemon_slug, card_data["name"])
                                    error("Original card data: %s", card_data)
                            else:
                                # Try multiple strategies to find the pokemon
                                dexId = 0

                                # Strategy 1: Try first word of card name
                                name_parts = card_data["name"].split(' ')
                                if name_parts:
                                    dexId = get_pokemon_id_by_name(connection, name_parts[0], language_ids[lang])

                                # Strategy 2: Try second word if available
                                if dexId == 0 and len(name_parts) > 1:
                                    dexId = get_pokemon_id_by_name(connection, name_parts[1], language_ids[lang])

                                # Strategy 3: Try cleaned pokemon name
                                if dexId == 0:
                                    dexId = get_pokemon_id_by_name(connection, real_pokemon_name, language_ids[lang])

                                # If still not found, try interactive mode or skip
                                if dexId == 0:
                                    if interactive:
                                        dexId = prompt_pokemon_identification(
                                            card_data["name"], real_pokemon_name, connection, language_ids[lang]
                                        )
                                        if dexId is None:
                                            info("Skipped card: %s", card_data["name"])
                                            continue
                                    else:
                                        error("Could not determine dexId for pokemon card: '%s' (id: %s)", card_data["name"], card_data["id"])
                                        error("Cleaned name: '%s'. Skipping this card.", real_pokemon_name)
                                        error("Original card data: %s", card_data)
                                        continue

                                # Clean the slug format for pokemon translation
                                pokemon_slug = f"pokemon/{dexId}/{lang}"
                                pokemon_id = insert_pokemon_if_not_exist(connection, dexId, pokemon_slug, real_pokemon_name, language_ids[lang])
                                if pokemon_id is None:
                                    error("Failed to create pokemon for dex_id=%s", dexId)
                                    error("Pokemon data: slug='%s', name='%s'", pokemon_slug, card_data["name"])
                                    error("Original card data: %s", card_data)
                            # Insert the pokemon card
                            if card_data.get("level"):
                                level = card_data["level"]
                            else:
                                level = 0
                            if card_data.get("hp"):
                                hp = card_data["hp"]
                            else:
                                hp = 0
                            pokemon_card_slug = f"{card_slug}/pokemon"
                            pokemon_card_id = insert_pokemon_card(connection, PokemonCard(pokemon_card_slug, card_id, pokemon_id, hp, level))
                            
                            if pokemon_card_id is None:
                                error("Failed to create pokemon card for card_id=%s", card_id)
                                error("Pokemon card data: slug='%s', pokemon_id=%s, hp=%s, level=%s", pokemon_card_slug, pokemon_id, hp, level)
                                error("Original card data: %s", card_data)
                            
                            if  card_data.get("types"):
                                # Insert the pokemon card elements
                                for type in card_data["types"]:
                                    insert_pokemon_card_element(connection, pokemon_card_id, type, language_ids[lang])
                        else:
                            error("Invalid category: %s", id_category)

                        # Note: Card rarity is already stored in card.rarity_id
                        # No need for separate card_rarity table since cards have only one rarity

                        # Add card variants
                        if card_data["variants"]["firstEdition"] == True:
                            insert_card_variant(connection, card_id, "firstEdition")
                        if card_data["variants"]["holo"] == True:
                            insert_card_variant(connection, card_id, "holo")
                        if card_data["variants"]["normal"] == True:
                            insert_card_variant(connection, card_id, "normal")
                        if card_data["variants"]["reverse"] == True:
                            insert_card_variant(connection, card_id, "reverse")
                        if card_data["variants"]["wPromo"] == True:
                            insert_card_variant(connection, card_id, "wPromo")

                        info("Scrapped card: %s - %s", card_data["id"], card_data["name"])
                        # Sleep to avoid overwhelming the API
                        time.sleep(0.05)

                    # Dry run summary for this set
                    if dry_run and cards_to_add:
                        print(f"\n--- Set: {set_data['name']} ({set_data['id']}) ---")
                        print(f"New cards to add: {len(cards_to_add)}")
                        for card in cards_to_add:
                            print(f"  - [{card['localId']}] {card['name']}")
                        total_new_cards += len(cards_to_add)

            info("Scrapped Bloc: %s", bloc_data["name"])

    # Final dry run summary
    if dry_run:
        print(f"\n=== DRY RUN SUMMARY ===")
        print(f"Total new cards: {total_new_cards}")
        print("No changes were made to the database.")
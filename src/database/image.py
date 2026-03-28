import mysql.connector
import uuid

class Image:
    def __init__(self, path, mime_type):
        self.path = path
        self.mime_type = mime_type

def insert_image(conn, data: Image):
    id = str(uuid.uuid4())
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO image (uuid, path, mime_type) VALUES (%s, %s, %s)",
            (id, data.path, data.mime_type)
        )

        # Valider les changements
        conn.commit()
        return id


    except mysql.connector.Error as err:
        print(f"Error creating image: {err}")
        conn.rollback()

    finally:
        cursor.close()


def get_series_needing_images(conn, lang_id):
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """SELECT st.id, s.slug, st.image_uuid
            FROM serie_translation st
            JOIN serie s ON st.serie_id = s.id
            WHERE st.translation_language_id = %s AND st.image_uuid IS NULL""",
            (lang_id,)
        )
        return cursor.fetchall()
    finally:
        cursor.close()


def get_all_series_with_images(conn, lang_id):
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            """SELECT st.id, s.slug, st.image_uuid
            FROM serie_translation st
            JOIN serie s ON st.serie_id = s.id
            WHERE st.translation_language_id = %s""",
            (lang_id,)
        )
        return cursor.fetchall()
    finally:
        cursor.close()


def _has_image_high_column(conn):
    """Check if card_translation has image_high_uuid column (requires migration 4)."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'card_translation' AND COLUMN_NAME = 'image_high_uuid'"
        )
        return cursor.fetchone()[0] > 0
    finally:
        cursor.close()


def get_cards_needing_images(conn, lang_id, serie_slug=None, limit=None):
    cursor = conn.cursor(dictionary=True)
    has_high = _has_image_high_column(conn)
    try:
        if has_high:
            select = "SELECT ct.id, c.slug, ct.image_uuid, ct.image_high_uuid"
            where_cond = "AND (ct.image_uuid IS NULL OR ct.image_high_uuid IS NULL)"
        else:
            select = "SELECT ct.id, c.slug, ct.image_uuid"
            where_cond = "AND ct.image_uuid IS NULL"

        query = f"""{select}
            FROM card_translation ct
            JOIN card c ON ct.card_id = c.id
            WHERE ct.translation_language_id = %s
              {where_cond}"""
        params = [lang_id]

        if serie_slug:
            query += " AND c.serie_id = (SELECT id FROM serie WHERE slug = %s)"
            params.append(serie_slug)

        if limit:
            query += " LIMIT %s"
            params.append(limit)

        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        if not has_high:
            for row in rows:
                row["image_high_uuid"] = None
        return rows
    finally:
        cursor.close()


def get_all_cards_with_images(conn, lang_id, serie_slug=None, limit=None):
    cursor = conn.cursor(dictionary=True)
    has_high = _has_image_high_column(conn)
    try:
        if has_high:
            select = "SELECT ct.id, c.slug, ct.image_uuid, ct.image_high_uuid"
        else:
            select = "SELECT ct.id, c.slug, ct.image_uuid"

        query = f"""{select}
            FROM card_translation ct
            JOIN card c ON ct.card_id = c.id
            WHERE ct.translation_language_id = %s"""
        params = [lang_id]

        if serie_slug:
            query += " AND c.serie_id = (SELECT id FROM serie WHERE slug = %s)"
            params.append(serie_slug)

        if limit:
            query += " LIMIT %s"
            params.append(limit)

        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        if not has_high:
            for row in rows:
                row["image_high_uuid"] = None
        return rows
    finally:
        cursor.close()


def update_serie_translation_image(conn, serie_translation_id, image_uuid):
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE serie_translation SET image_uuid = %s WHERE id = %s",
            (image_uuid, serie_translation_id)
        )
        conn.commit()
    except mysql.connector.Error as err:
        print(f"Error updating serie_translation image: {err}")
        conn.rollback()
    finally:
        cursor.close()


def update_card_translation_image_low(conn, card_translation_id, image_uuid):
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE card_translation SET image_uuid = %s WHERE id = %s",
            (image_uuid, card_translation_id)
        )
        conn.commit()
    except mysql.connector.Error as err:
        print(f"Error updating card_translation image_uuid: {err}")
        conn.rollback()
    finally:
        cursor.close()


def update_card_translation_image_high(conn, card_translation_id, image_high_uuid):
    if not _has_image_high_column(conn):
        print("  WARN: image_high_uuid column not found (migration 4 not applied), skipping high-res update")
        return
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE card_translation SET image_high_uuid = %s WHERE id = %s",
            (image_high_uuid, card_translation_id)
        )
        conn.commit()
    except mysql.connector.Error as err:
        print(f"Error updating card_translation image_high_uuid: {err}")
        conn.rollback()
    finally:
        cursor.close()
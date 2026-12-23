def migrate(cr, version):
    # Keep retired records and their credentials out of the active connections.
    cr.execute("ALTER TABLE ocu_connection ADD COLUMN IF NOT EXISTS active boolean DEFAULT TRUE")
    cr.execute("""
        UPDATE ocu_connection SET active = FALSE, enabled = FALSE, role = 'target'
        WHERE role = 'ose'
    """)
    cr.execute("""
        WITH ranked AS (
            SELECT id, row_number() OVER (
                PARTITION BY config_id ORDER BY
                CASE WHEN enabled AND coalesce(url, '') <> '' THEN 0 ELSE 1 END, id
            ) AS position,
            count(*) FILTER (WHERE enabled AND coalesce(url, '') <> '')
                OVER (PARTITION BY config_id) AS enabled_count
            FROM ocu_connection WHERE role = 'legacy' AND active
        )
        UPDATE ocu_connection AS c
        SET active = (r.position = 1), enabled = FALSE
        FROM ranked AS r
        WHERE c.id = r.id AND (r.position > 1 OR r.enabled_count > 1)
    """)

def migrate(cr, version):
    # Keep the old values for reference without requiring them on new companies.
    cr.execute("""
        SELECT 1 FROM pg_attribute
         WHERE attrelid = to_regclass('opos_config')
           AND attname = 'interval' AND NOT attisdropped
    """)
    if cr.fetchone():
        cr.execute("""
            ALTER TABLE opos_config
                DROP CONSTRAINT IF EXISTS opos_config_positive_time,
                ALTER COLUMN "interval" DROP NOT NULL
        """)

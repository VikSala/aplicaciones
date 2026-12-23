def migrate(cr, version):
    # Keep the old values for reference without requiring them on new companies.
    cr.execute("""
        SELECT 1 FROM pg_attribute
         WHERE attrelid = to_regclass('ocos_config')
           AND attname = 'interval' AND NOT attisdropped
    """)
    if cr.fetchone():
        cr.execute("""
            ALTER TABLE ocos_config
                DROP CONSTRAINT IF EXISTS ocos_config_positive_time,
                ALTER COLUMN "interval" DROP NOT NULL
        """)

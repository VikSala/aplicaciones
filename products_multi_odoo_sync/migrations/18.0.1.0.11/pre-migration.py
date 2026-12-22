def migrate(cr, version):
    # Existing targets may still have the required per-target selector from 18.0.1.0.10.
    # Preserve its old values while allowing new targets without the retired field.
    cr.execute("""
        SELECT 1 FROM pg_attribute
         WHERE attrelid = to_regclass('opos_target')
           AND attname = 'optima_mode' AND attnotnull AND NOT attisdropped
    """)
    if cr.fetchone():
        cr.execute("ALTER TABLE opos_target ALTER COLUMN optima_mode DROP NOT NULL")

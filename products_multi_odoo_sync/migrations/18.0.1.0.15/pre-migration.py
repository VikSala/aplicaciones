def migrate(cr, version):
    # Expire only obsolete transient forms. Never reinterpret a saved dry run as a send.
    cr.execute("""
        SELECT 1 FROM pg_attribute
         WHERE attrelid = to_regclass('opos_wizard')
           AND attname = 'preview' AND NOT attisdropped
    """)
    if cr.fetchone():
        cr.execute("""
            DELETE FROM opos_wizard
             WHERE preview IS TRUE OR mode NOT IN ('single', 'pending')
        """)

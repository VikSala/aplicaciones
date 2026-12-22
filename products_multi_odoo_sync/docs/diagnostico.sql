-- Solo lectura. Ejecutar en la base de origen con un usuario de consulta.
-- Una fila por campo y vista activa que lo menciona directamente.
-- Los nombres de campos de subformularios pueden pertenecer a modelos relacionados.
WITH campos AS (
    SELECT f.id, f.name, f.model, f.state,
           string_agg(DISTINCT data.module, ', ' ORDER BY data.module) AS modulos
    FROM ir_model_fields f
    LEFT JOIN ir_model_data data ON data.model = 'ir.model.fields' AND data.res_id = f.id
    WHERE f.model IN ('product.template', 'product.product')
    GROUP BY f.id, f.name, f.model, f.state
), vistas AS (
    SELECT v.id, v.model, v.name,
           coalesce(d.module || '.' || d.name, 'ID ' || v.id::text) AS xml_id,
           CASE WHEN jsonb_typeof(to_jsonb(v.arch_db)) = 'object'
                THEN coalesce(to_jsonb(v.arch_db)->>'en_US', to_jsonb(v.arch_db)->>'es_ES')
                ELSE v.arch_db::text END AS arquitectura
    FROM ir_ui_view v
    LEFT JOIN ir_model_data d ON d.model = 'ir.ui.view' AND d.res_id = v.id
    WHERE v.active AND v.model IN ('product.template','product.product')
      AND v.type IN ('form','list')
), referencias AS (
    SELECT DISTINCT v.model, v.xml_id, (m.capturas)[1] AS campo
    FROM vistas v
    CROSS JOIN LATERAL regexp_matches(v.arquitectura,
        $re$<field[[:space:]][^>]*?\mname[[:space:]]*=[[:space:]]*["']([a-zA-Z0-9_]+)["']$re$, 'g') AS m(capturas)
    UNION
    SELECT 'product.template','Campos de interés', unnest(ARRAY[
        'website_description','product_brand_id','invoice_policy','product_tag_ids',
        'is_storable','public_categ_ids','is_published','out_of_stock_message',
        'allow_out_of_stock_order','show_availability','available_threshold',
        'x_url','x_almacen_local','x_icono1','x_icono2','x_icono3','x_icono4',
        'x_icono5','x_icono6','x_icono7','x_icono8'])
)
SELECT r.model AS modelo, r.campo, r.xml_id AS vista,
       CASE WHEN c.id IS NULL THEN 'Revisar modelo o subvista'
            WHEN c.state = 'manual' THEN 'Campo manual'
            ELSE coalesce(c.modulos, 'Sin identificador externo') END AS origen_campo
FROM referencias r
LEFT JOIN campos c ON c.model = r.model AND c.name = r.campo
ORDER BY r.model, r.campo, r.xml_id;

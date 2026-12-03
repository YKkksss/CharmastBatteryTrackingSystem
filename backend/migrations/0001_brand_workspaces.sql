CREATE TABLE IF NOT EXISTS public.brand_workspaces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code varchar(64) NOT NULL,
    internal_name text NOT NULL,
    created_at timestamptz(3) NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS brand_workspaces_code_key ON public.brand_workspaces (code);

DO $migration$
BEGIN
    IF EXISTS (
        SELECT name, data_type FROM (VALUES
            ('id', 'uuid'),
            ('code', 'character varying(64)'),
            ('internal_name', 'text'),
            ('created_at', 'timestamp(3) with time zone')
        ) AS expected(name, data_type)
        EXCEPT
        SELECT attname, format_type(atttypid, atttypmod)
        FROM pg_attribute
        WHERE attrelid = 'public.brand_workspaces'::regclass AND attnotnull AND NOT attisdropped
    ) OR EXISTS (
        SELECT name FROM (VALUES ('id'), ('created_at')) AS expected(name)
        EXCEPT
        SELECT attname FROM pg_attribute
        WHERE attrelid = 'public.brand_workspaces'::regclass AND atthasdef AND NOT attisdropped
    ) OR EXISTS (
        SELECT name FROM (VALUES ('id'), ('code')) AS expected(name)
        EXCEPT
        SELECT a.attname FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
        WHERE i.indrelid = 'public.brand_workspaces'::regclass AND i.indisunique AND i.indisvalid
          AND i.indnkeyatts = 1 AND i.indpred IS NULL AND (a.attname <> 'id' OR i.indisprimary)
    ) THEN
        RAISE EXCEPTION '现有品牌表结构与初始迁移不匹配，请核对结构后再部署';
    END IF;
END
$migration$;

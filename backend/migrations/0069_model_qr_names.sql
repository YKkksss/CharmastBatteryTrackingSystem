ALTER TABLE public.model_qr_codes ADD COLUMN qr_name text;
WITH numbered AS (
    SELECT id, row_number() OVER (PARTITION BY model_id ORDER BY deleted_at IS NOT NULL, created_at, id) AS seq
    FROM public.model_qr_codes
)
UPDATE public.model_qr_codes q SET qr_name = '二维码 ' || numbered.seq
FROM numbered WHERE q.id = numbered.id;

ALTER TABLE public.model_qr_codes ALTER COLUMN qr_name SET NOT NULL,
    ADD CONSTRAINT model_qr_name_length CHECK (qr_name = btrim(qr_name) AND char_length(qr_name) BETWEEN 1 AND 50);

CREATE UNIQUE INDEX model_qr_unique_name ON public.model_qr_codes (model_id, lower(qr_name))
    WHERE deleted_at IS NULL;

ALTER TABLE public.product_models
    ADD COLUMN import_batch_code text,
    ADD COLUMN import_manufacture_month date,
    ADD CONSTRAINT product_models_import_batch_check CHECK (
        (import_batch_code IS NULL AND import_manufacture_month IS NULL)
        OR (import_batch_code IS NOT NULL AND import_manufacture_month IS NOT NULL
            AND length(import_batch_code) BETWEEN 1 AND 120
            AND EXTRACT(DAY FROM import_manufacture_month) = 1
            AND EXTRACT(YEAR FROM import_manufacture_month) BETWEEN 1 AND 9999)
    );

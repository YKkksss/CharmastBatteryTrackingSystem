CREATE TABLE public.scan_system_translations (
    source_locale text NOT NULL,
    locale text NOT NULL,
    field_key text NOT NULL,
    source_hash text NOT NULL,
    translated_text text NOT NULL,
    PRIMARY KEY (source_locale, locale, field_key, source_hash)
);

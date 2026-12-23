ALTER TABLE public.model_qr_codes
    ADD COLUMN requested_quantity integer CHECK (requested_quantity > 0),
    ADD COLUMN po_number varchar(128) CHECK (btrim(po_number) <> ''),
    ADD COLUMN sn_code varchar(128) CHECK (btrim(sn_code) <> ''),
    ADD COLUMN basic_version integer NOT NULL DEFAULT 1 CHECK (basic_version > 0),
    ADD COLUMN request_hash bytea CHECK (octet_length(request_hash) = 32);

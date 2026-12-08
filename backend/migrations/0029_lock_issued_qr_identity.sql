ALTER TABLE public.product_models
    ADD CONSTRAINT product_models_qr_identity_key UNIQUE (brand_id, id, brand_model);

ALTER TABLE public.production_batches
    ADD CONSTRAINT production_batches_qr_identity_key UNIQUE (brand_id, id, batch_code);

CREATE TABLE public.issued_qr_identities (
    brand_id uuid NOT NULL,
    model_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    route_id uuid NOT NULL,
    brand_model text NOT NULL,
    batch_code text NOT NULL,
    PRIMARY KEY (brand_id, batch_id),
    FOREIGN KEY (brand_id, batch_id, route_id)
        REFERENCES public.batch_routes (brand_id, batch_id, id) ON UPDATE RESTRICT,
    CONSTRAINT product_models_qr_identity_locked
        FOREIGN KEY (brand_id, model_id, brand_model)
        REFERENCES public.product_models (brand_id, id, brand_model) ON UPDATE RESTRICT,
    CONSTRAINT production_batches_qr_identity_locked
        FOREIGN KEY (brand_id, batch_id, batch_code)
        REFERENCES public.production_batches (brand_id, id, batch_code) ON UPDATE RESTRICT
);

CREATE INDEX issued_qr_identities_model_idx ON public.issued_qr_identities (brand_id, model_id);

INSERT INTO public.issued_qr_identities (brand_id, model_id, batch_id, route_id, brand_model, batch_code)
SELECT b.brand_id, b.model_id, b.id, r.id, m.brand_model, b.batch_code
FROM public.batch_routes r
JOIN public.production_batches b ON b.brand_id = r.brand_id AND b.id = r.batch_id
JOIN public.product_models m ON m.brand_id = b.brand_id AND m.id = b.model_id
WHERE r.kind = 'primary' AND b.status <> 'deleted_test' AND (r.preprinted_at IS NOT NULL OR r.issued_at IS NOT NULL);

CREATE FUNCTION public.record_issued_qr_identity() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO public.issued_qr_identities (brand_id, model_id, batch_id, route_id, brand_model, batch_code)
    SELECT b.brand_id, b.model_id, b.id, NEW.id, m.brand_model, b.batch_code
    FROM public.production_batches b
    JOIN public.product_models m ON m.brand_id = b.brand_id AND m.id = b.model_id
    WHERE b.brand_id = NEW.brand_id AND b.id = NEW.batch_id AND b.status <> 'deleted_test'
    ON CONFLICT (brand_id, batch_id) DO NOTHING;
    RETURN NULL;
END;
$$;

CREATE TRIGGER batch_routes_record_issued_qr_identity
    AFTER INSERT OR UPDATE OF preprinted_at, issued_at ON public.batch_routes
    FOR EACH ROW WHEN (NEW.kind = 'primary' AND (NEW.preprinted_at IS NOT NULL OR NEW.issued_at IS NOT NULL))
    EXECUTE FUNCTION public.record_issued_qr_identity();

CREATE FUNCTION public.guard_issued_qr_identity() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND EXISTS (
        SELECT 1 FROM public.production_batches
        WHERE brand_id = OLD.brand_id AND id = OLD.batch_id AND status = 'deleted_test'
    ) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION '二维码身份记录只能随批次删除，名称与批号不得改写' USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER issued_qr_identities_preserve
    BEFORE UPDATE OR DELETE ON public.issued_qr_identities
    FOR EACH ROW EXECUTE FUNCTION public.guard_issued_qr_identity();

CREATE FUNCTION public.release_deleted_qr_identity() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM public.issued_qr_identities WHERE brand_id = NEW.brand_id AND batch_id = NEW.id;
    RETURN NULL;
END;
$$;

CREATE TRIGGER production_batches_release_deleted_qr_identity
    AFTER UPDATE OF status ON public.production_batches
    FOR EACH ROW WHEN (OLD.status <> 'deleted_test' AND NEW.status = 'deleted_test')
    EXECUTE FUNCTION public.release_deleted_qr_identity();

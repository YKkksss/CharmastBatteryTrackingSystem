ALTER TABLE public.brand_domains ADD UNIQUE (brand_id, id, host);

CREATE TABLE public.batch_routes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    domain_id uuid NOT NULL,
    host text NOT NULL,
    batch_id uuid NOT NULL,
    exact_path text COLLATE "C" NOT NULL CHECK (length(exact_path) BETWEEN 2 AND 2048 AND exact_path ~ '^/[^?#[:space:][:cntrl:]]+$'),
    issued_query text COLLATE "C" NOT NULL DEFAULT '' CHECK (issued_query !~ '[#[:space:][:cntrl:]]'),
    kind text NOT NULL CHECK (kind IN ('primary', 'alias')),
    state text NOT NULL DEFAULT 'reserved' CHECK (state IN ('reserved', 'serving', 'tombstone')),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    issued_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (brand_id, domain_id, host) REFERENCES public.brand_domains (brand_id, id, host),
    FOREIGN KEY (brand_id, batch_id) REFERENCES public.production_batches (brand_id, id),
    UNIQUE (domain_id, exact_path),
    UNIQUE (brand_id, id),
    UNIQUE (brand_id, batch_id, id),
    CHECK (kind <> 'primary' OR (
        exact_path ~ '^/battery-info/m-[0-9a-f]{32}/b-[0-9a-f]{32}$'
        AND right(exact_path, 32) = replace(batch_id::text, '-', '')
        AND issued_query = 'source=qr'
    ))
);

CREATE UNIQUE INDEX batch_routes_primary_idx ON public.batch_routes (brand_id, batch_id) WHERE kind = 'primary';

CREATE FUNCTION public.preserve_batch_route_address() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '批次地址必须保留历史占位' USING ERRCODE = '23514';
    END IF;

    IF (NEW.id, NEW.brand_id, NEW.domain_id, NEW.host, NEW.batch_id, NEW.exact_path, NEW.issued_query, NEW.kind, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.brand_id, OLD.domain_id, OLD.host, OLD.batch_id, OLD.exact_path, OLD.issued_query, OLD.kind, OLD.created_at)
       OR (OLD.issued_at IS NOT NULL AND NEW.issued_at IS DISTINCT FROM OLD.issued_at) THEN
        RAISE EXCEPTION '已分配的批次地址不能修改归属或地址' USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER batch_routes_preserve_address
BEFORE UPDATE OR DELETE ON public.batch_routes
FOR EACH ROW EXECUTE FUNCTION public.preserve_batch_route_address();

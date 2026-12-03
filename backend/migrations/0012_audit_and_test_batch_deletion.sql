ALTER TABLE public.batch_routes ADD COLUMN ever_served boolean NOT NULL DEFAULT false;
UPDATE public.batch_routes SET ever_served = true WHERE state = 'serving';

CREATE TABLE public.test_batch_deletions (
    brand_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES public.app_users (id),
    request_key text COLLATE "C" NOT NULL CHECK (request_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    PRIMARY KEY (brand_id, batch_id),
    FOREIGN KEY (brand_id, batch_id) REFERENCES public.production_batches (brand_id, id)
);

CREATE INDEX audit_events_business_time_idx
    ON public.audit_events (occurred_at DESC, id) WHERE brand_id IS NOT NULL;

CREATE FUNCTION public.test_batch_delete_eligibility(target_brand uuid, target_batch uuid, usage text)
RETURNS TABLE (blocker text, has_reserved_address boolean)
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN usage <> 'test' THEN 'production_batch'
        WHEN COALESCE(bool_or(ever_served OR state IN ('serving', 'tombstone')), false) THEN 'published_batch'
        WHEN COALESCE(bool_or(issued_at IS NOT NULL), false) THEN 'issued_qr'
        WHEN EXISTS (
            SELECT 1 FROM public.legacy_qr_routes
            WHERE brand_id = target_brand AND batch_id = target_batch
        ) THEN 'legacy_address'
    END, COALESCE(bool_or(state = 'reserved'), false)
    FROM public.batch_routes
    WHERE brand_id = target_brand AND batch_id = target_batch;
$$;

CREATE FUNCTION public.guard_test_batch_deletion() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'deleted_test' THEN
        RAISE EXCEPTION '测试批次删除状态不可更改' USING ERRCODE = '23514';
    END IF;
    IF NEW.usage_class <> 'test'
       OR EXISTS (
            SELECT 1 FROM public.test_batch_delete_eligibility(OLD.brand_id, OLD.id, OLD.usage_class)
            WHERE blocker IS NOT NULL
       )
       OR NOT EXISTS (
            SELECT 1 FROM public.test_batch_deletions WHERE brand_id = OLD.brand_id AND batch_id = OLD.id
       ) THEN
        RAISE EXCEPTION '该批次不能执行测试批次删除' USING ERRCODE = '23514';
    END IF;
    UPDATE public.batch_routes SET state = 'tombstone', version = version + 1
    WHERE brand_id = OLD.brand_id AND batch_id = OLD.id AND state = 'reserved';
    RETURN NULL;
END;
$$;

CREATE TRIGGER production_batches_guard_test_deletion AFTER UPDATE OF status ON public.production_batches
FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status AND 'deleted_test' IN (OLD.status, NEW.status))
EXECUTE FUNCTION public.guard_test_batch_deletion();

CREATE FUNCTION public.lock_address_batch(write_brand uuid, write_batch uuid) RETURNS text
LANGUAGE sql AS $$
    SELECT status FROM public.production_batches WHERE brand_id = write_brand AND id = write_batch FOR NO KEY UPDATE;
$$;

CREATE FUNCTION public.guard_batch_route_lifecycle() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    batch_status text;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        SELECT status INTO batch_status
        FROM public.production_batches WHERE brand_id = NEW.brand_id AND id = NEW.batch_id FOR NO KEY UPDATE NOWAIT;
    ELSE
        batch_status := public.lock_address_batch(NEW.brand_id, NEW.batch_id);
    END IF;

    IF batch_status = 'deleted_test'
       AND (TG_OP = 'INSERT' OR NEW.state <> 'tombstone' OR NEW.issued_at IS NOT NULL OR NEW.ever_served) THEN
        RAISE EXCEPTION '已删除测试批次的地址只能保留原占位' USING ERRCODE = '23514';
    END IF;
    NEW.ever_served := NEW.ever_served OR NEW.state = 'serving';
    IF TG_OP = 'UPDATE' THEN
        NEW.ever_served := NEW.ever_served OR OLD.ever_served OR OLD.state = 'serving';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER batch_routes_batch_lifecycle BEFORE INSERT OR UPDATE ON public.batch_routes
FOR EACH ROW EXECUTE FUNCTION public.guard_batch_route_lifecycle();

CREATE FUNCTION public.guard_deleted_batch_legacy_route() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF public.lock_address_batch(NEW.brand_id, NEW.batch_id) = 'deleted_test' THEN
        RAISE EXCEPTION '已删除测试批次不能登记历史地址' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER legacy_qr_routes_batch_lifecycle BEFORE INSERT ON public.legacy_qr_routes
FOR EACH ROW EXECUTE FUNCTION public.guard_deleted_batch_legacy_route();

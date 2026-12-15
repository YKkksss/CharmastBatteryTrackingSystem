ALTER TABLE public.management_change_requests
    DROP CONSTRAINT management_change_requests_state_check,
    DROP CONSTRAINT management_change_requests_check2,
    ADD COLUMN withdrawn_at timestamptz,
    ADD COLUMN resource_key text,
    ADD COLUMN target_id uuid,
    ADD COLUMN target_kind text,
    ADD COLUMN latest_values jsonb,
    ADD CONSTRAINT management_state CHECK (state IN ('pending','approved','applied','rejected','conflict','withdrawn')),
    ADD CONSTRAINT management_withdrawal CHECK ((state = 'withdrawn') = (withdrawn_at IS NOT NULL)),
    ADD CONSTRAINT management_reviewer CHECK ((state IN ('pending','withdrawn')) = (reviewer_id IS NULL));

UPDATE public.management_change_requests
SET resource_key = CASE
    WHEN request_type = 'brand_create' THEN 'new-brand:' || lower(proposed_values->>'code')
    WHEN request_type IN ('brand_update', 'brand_delete') THEN 'brand:' || brand_id
    ELSE request_type || ':' || coalesce(brand_id::text, '') || ':' || lower(trim(target_label))
END;

CREATE INDEX management_active_resource ON public.management_change_requests (resource_key)
    WHERE state IN ('pending','approved');

CREATE FUNCTION public.guard_brand_pending_deletion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM id FROM public.brand_workspaces WHERE id = NEW.brand_id FOR SHARE;
    IF EXISTS (SELECT 1 FROM public.management_change_requests
               WHERE brand_id = NEW.brand_id AND request_type = 'brand_delete' AND state = 'pending') THEN
        RAISE EXCEPTION '该品牌正在申请删除，暂不能新增型号或绑定域名。' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER model_pending_brand_delete BEFORE INSERT ON public.product_models
FOR EACH ROW EXECUTE FUNCTION public.guard_brand_pending_deletion();

CREATE TRIGGER domain_pending_brand_delete BEFORE INSERT ON public.brand_domains
FOR EACH ROW EXECUTE FUNCTION public.guard_brand_pending_deletion();

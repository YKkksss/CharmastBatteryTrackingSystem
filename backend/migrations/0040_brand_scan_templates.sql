CREATE TABLE public.brand_scan_template_revisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    layout jsonb NOT NULL CHECK (jsonb_typeof(layout) = 'object'),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'returned')),
    participants uuid[] NOT NULL CHECK (cardinality(participants) > 0),
    submitted_by uuid NOT NULL REFERENCES public.app_users (id),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_by uuid REFERENCES public.app_users (id),
    decided_at timestamptz,
    reason text,
    UNIQUE (brand_id, id),
    CHECK ((status = 'pending') = (decided_by IS NULL)),
    CHECK ((decided_at IS NULL) = (decided_by IS NULL)),
    CHECK (decided_by IS NULL OR NOT decided_by = ANY (participants))
);

CREATE UNIQUE INDEX brand_scan_template_pending_idx
    ON public.brand_scan_template_revisions (brand_id) WHERE status = 'pending';

CREATE INDEX brand_scan_template_history_idx
    ON public.brand_scan_template_revisions (brand_id, submitted_at DESC, id DESC);

CREATE TABLE public.brand_scan_templates (
    brand_id uuid PRIMARY KEY REFERENCES public.brand_workspaces (id),
    draft jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(draft) = 'object'),
    draft_editors uuid[] NOT NULL DEFAULT '{}'::uuid[],
    active_revision_id uuid,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    FOREIGN KEY (brand_id, active_revision_id) REFERENCES public.brand_scan_template_revisions (brand_id, id)
);

ALTER TABLE public.model_qr_codes
    ADD COLUMN template_revision_id uuid,
    ADD FOREIGN KEY (brand_id, template_revision_id) REFERENCES public.brand_scan_template_revisions (brand_id, id);

ALTER TABLE public.model_qr_pages
    ADD COLUMN layout jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(layout) = 'object');

CREATE FUNCTION public.preserve_model_qr_template() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.template_revision_id IS DISTINCT FROM NEW.template_revision_id THEN
        RAISE EXCEPTION '已分配的二维码模板版本不可更改' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER model_qr_template_guard BEFORE UPDATE OF template_revision_id ON public.model_qr_codes
FOR EACH ROW EXECUTE FUNCTION public.preserve_model_qr_template();

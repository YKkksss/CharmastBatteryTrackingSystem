CREATE TABLE public.named_brand_scan_templates (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    is_default boolean NOT NULL DEFAULT false,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    draft jsonb CHECK (jsonb_typeof(draft) = 'object'),
    draft_editors uuid[] NOT NULL DEFAULT '{}'::uuid[],
    draft_restored_from_revision_id uuid,
    draft_restored_by uuid REFERENCES public.app_users (id),
    draft_restored_at timestamptz,
    archived_at timestamptz,
    PRIMARY KEY (brand_id, id),
    CHECK (is_default = (brand_id = id)),
    CHECK (NOT is_default OR archived_at IS NULL),
    CHECK ((draft_restored_from_revision_id IS NULL) = (draft_restored_by IS NULL)),
    CHECK ((draft_restored_by IS NULL) = (draft_restored_at IS NULL))
);

CREATE UNIQUE INDEX named_brand_scan_template_name_idx
    ON public.named_brand_scan_templates (brand_id, lower(name)) WHERE archived_at IS NULL;

INSERT INTO public.named_brand_scan_templates (id, brand_id, name, is_default)
SELECT id, id, '默认模板', true FROM public.brand_workspaces;

CREATE FUNCTION public.seed_default_brand_scan_template() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO public.named_brand_scan_templates (id, brand_id, name, is_default)
    VALUES (NEW.id, NEW.id, '默认模板', true);
    RETURN NEW;
END;
$$;

CREATE TRIGGER brand_default_scan_template AFTER INSERT ON public.brand_workspaces
FOR EACH ROW EXECUTE FUNCTION public.seed_default_brand_scan_template();

ALTER TABLE public.brand_scan_templates ADD COLUMN legacy_template_id uuid;

INSERT INTO public.brand_scan_templates (brand_id)
SELECT DISTINCT brand_id FROM public.brand_scan_template_revisions ON CONFLICT (brand_id) DO NOTHING;

WITH legacy AS (
    INSERT INTO public.named_brand_scan_templates
        (brand_id, name, version, draft, draft_editors, draft_restored_from_revision_id, draft_restored_by, draft_restored_at)
    SELECT t.brand_id, '原品牌模板', t.version,
        CASE WHEN t.draft IS DISTINCT FROM COALESCE(a.layout, '{}'::jsonb)
            OR t.draft_restored_from_revision_id IS NOT NULL OR latest.status IN ('pending', 'returned')
            THEN t.draft END,
        t.draft_editors, t.draft_restored_from_revision_id, t.draft_restored_by, t.draft_restored_at
    FROM public.brand_scan_templates t
    LEFT JOIN public.brand_scan_template_revisions a ON a.brand_id = t.brand_id AND a.id = t.active_revision_id
    LEFT JOIN LATERAL (
        SELECT status FROM public.brand_scan_template_revisions
        WHERE brand_id = t.brand_id ORDER BY revision_number DESC LIMIT 1
    ) latest ON true
    WHERE t.draft != '{}'::jsonb OR t.draft_restored_from_revision_id IS NOT NULL OR latest.status IS NOT NULL
    RETURNING brand_id, id
)
UPDATE public.brand_scan_templates t SET legacy_template_id = legacy.id FROM legacy WHERE t.brand_id = legacy.brand_id;

UPDATE public.named_brand_scan_templates n SET version = t.version
FROM public.brand_scan_templates t
WHERE n.brand_id = t.brand_id AND n.is_default AND t.legacy_template_id IS NULL;

ALTER TABLE public.brand_scan_templates
    ADD FOREIGN KEY (brand_id, legacy_template_id) REFERENCES public.named_brand_scan_templates (brand_id, id);

ALTER TABLE public.brand_scan_template_revisions
    ADD COLUMN template_id uuid,
    ADD COLUMN effective_at timestamptz;

UPDATE public.brand_scan_template_revisions r
SET template_id = t.legacy_template_id, effective_at = CASE WHEN r.status = 'approved' THEN r.decided_at END
FROM public.brand_scan_templates t WHERE t.brand_id = r.brand_id;

ALTER TABLE public.brand_scan_template_revisions
    ALTER COLUMN template_id SET NOT NULL,
    DROP CONSTRAINT brand_scan_template_revisions_brand_id_revision_number_key,
    ADD UNIQUE (brand_id, template_id, revision_number),
    ADD UNIQUE (brand_id, template_id, id),
    ADD FOREIGN KEY (brand_id, template_id) REFERENCES public.named_brand_scan_templates (brand_id, id);

ALTER TABLE public.named_brand_scan_templates
    ADD FOREIGN KEY (brand_id, id, draft_restored_from_revision_id)
        REFERENCES public.brand_scan_template_revisions (brand_id, template_id, id);

DROP INDEX public.brand_scan_template_pending_idx;

CREATE UNIQUE INDEX brand_scan_template_pending_idx
    ON public.brand_scan_template_revisions (brand_id, template_id) WHERE status = 'pending';

CREATE TABLE public.brand_scan_template_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    template_id uuid NOT NULL,
    revision_id uuid,
    operation text NOT NULL CHECK (operation IN ('content', 'activate', 'delete')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'returned')),
    activate_on_approval boolean NOT NULL DEFAULT false,
    participants uuid[] NOT NULL CHECK (cardinality(participants) > 0),
    submitted_by uuid NOT NULL REFERENCES public.app_users (id),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_by uuid REFERENCES public.app_users (id),
    decided_at timestamptz,
    reason text,
    FOREIGN KEY (brand_id, template_id) REFERENCES public.named_brand_scan_templates (brand_id, id),
    FOREIGN KEY (brand_id, template_id, revision_id) REFERENCES public.brand_scan_template_revisions (brand_id, template_id, id),
    CHECK (operation <> 'content' OR revision_id IS NOT DISTINCT FROM id),
    CHECK (operation = 'content' OR NOT activate_on_approval),
    CHECK ((status = 'pending') = (decided_by IS NULL)),
    CHECK ((decided_at IS NULL) = (decided_by IS NULL)),
    CHECK (decided_by IS NULL OR NOT decided_by = ANY (participants))
);

INSERT INTO public.brand_scan_template_reviews
    (id, brand_id, template_id, revision_id, operation, status, activate_on_approval, participants,
     submitted_by, submitted_at, decided_by, decided_at, reason)
SELECT id, brand_id, template_id, id, 'content', status, true, participants,
    submitted_by, submitted_at, decided_by, decided_at, reason
FROM public.brand_scan_template_revisions;

CREATE UNIQUE INDEX brand_scan_template_review_pending_idx
    ON public.brand_scan_template_reviews (brand_id, template_id) WHERE status = 'pending';

CREATE UNIQUE INDEX brand_scan_template_activation_pending_idx
    ON public.brand_scan_template_reviews (brand_id)
    WHERE status = 'pending' AND (operation = 'activate' OR activate_on_approval);

CREATE INDEX brand_scan_template_review_latest_idx
    ON public.brand_scan_template_reviews (brand_id, template_id, submitted_at DESC, id DESC);

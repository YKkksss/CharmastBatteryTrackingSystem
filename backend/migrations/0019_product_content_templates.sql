CREATE TABLE public.product_content_templates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 500),
    updated_by uuid NOT NULL REFERENCES public.app_users (id),
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (brand_id, id)
);

CREATE UNIQUE INDEX product_content_templates_name_idx
    ON public.product_content_templates (brand_id, lower(name));

ALTER TABLE public.product_models
    ADD COLUMN product_template_id uuid,
    ADD FOREIGN KEY (brand_id, product_template_id) REFERENCES public.product_content_templates (brand_id, id);

CREATE INDEX product_models_product_template_idx
    ON public.product_models (brand_id, product_template_id) WHERE product_template_id IS NOT NULL;

ALTER TABLE public.content_subjects
    DROP CONSTRAINT content_subjects_owner_check,
    ADD COLUMN product_template_id uuid,
    ADD FOREIGN KEY (brand_id, product_template_id) REFERENCES public.product_content_templates (brand_id, id),
    ADD CONSTRAINT content_subjects_owner_check CHECK (
        (subject_kind = 'brand_template' AND num_nonnulls(model_id, variant_id, batch_id, product_template_id) = 0)
        OR (subject_kind = 'model_default' AND model_id IS NOT NULL AND num_nonnulls(variant_id, batch_id, product_template_id) = 0)
        OR (subject_kind = 'variant_default' AND variant_id IS NOT NULL AND num_nonnulls(model_id, batch_id, product_template_id) = 0)
        OR (subject_kind = 'batch' AND batch_id IS NOT NULL AND num_nonnulls(model_id, variant_id, product_template_id) = 0 AND effective_revision_id IS NULL)
        OR (subject_kind = 'product_template' AND product_template_id IS NOT NULL AND num_nonnulls(model_id, variant_id, batch_id) = 0)
    );

CREATE UNIQUE INDEX content_subjects_product_template_idx
    ON public.content_subjects (brand_id, product_template_id) WHERE product_template_id IS NOT NULL;

ALTER TABLE public.content_revisions
    ADD COLUMN product_template_source_revision_id uuid,
    ADD FOREIGN KEY (brand_id, product_template_source_revision_id) REFERENCES public.content_revisions (brand_id, id);

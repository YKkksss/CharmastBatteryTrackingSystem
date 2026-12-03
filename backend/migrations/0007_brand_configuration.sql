CREATE TABLE public.brand_domains (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    host text NOT NULL UNIQUE CHECK (length(host) <= 253 AND host COLLATE "C" ~ '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'),
    platform text CHECK (platform IN ('shopify', 'wordpress', 'custom')),
    official_site_url text NOT NULL CHECK (official_site_url LIKE 'https://%'),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'verified', 'failed', 'retired')),
    active_for_new_routes boolean NOT NULL DEFAULT false,
    dns_verified_at timestamptz,
    tls_verified_at timestamptz,
    tls_expires_at timestamptz,
    last_checked_at timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (brand_id, id),
    CHECK (state <> 'verified' OR (dns_verified_at IS NOT NULL AND tls_verified_at IS NOT NULL AND tls_expires_at IS NOT NULL)),
    CHECK (NOT active_for_new_routes OR state = 'verified')
);

CREATE UNIQUE INDEX brand_domains_new_routes_idx
    ON public.brand_domains (brand_id) WHERE active_for_new_routes;

CREATE TABLE public.brand_logo_files (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    sha256 bytea NOT NULL CHECK (octet_length(sha256) = 32),
    data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 2097152 AND sha256 = pg_catalog.sha256(data)),
    created_by uuid NOT NULL REFERENCES public.app_users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (brand_id, id),
    UNIQUE (brand_id, sha256)
);

CREATE TABLE public.content_subjects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    subject_kind text NOT NULL CHECK (subject_kind = 'brand_template'),
    draft_revision_id uuid,
    draft_version bigint NOT NULL DEFAULT 0 CHECK (draft_version >= 0),
    effective_revision_id uuid,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (brand_id, id),
    CHECK ((draft_version = 0) = (draft_revision_id IS NULL))
);

CREATE UNIQUE INDEX brand_template_subject_idx
    ON public.content_subjects (brand_id) WHERE subject_kind = 'brand_template';

CREATE TABLE public.content_revisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL,
    subject_id uuid NOT NULL,
    revision_no bigint NOT NULL CHECK (revision_no > 0),
    revision_kind text NOT NULL CHECK (revision_kind IN ('draft', 'submission', 'template_target')),
    parent_revision_id uuid,
    schema_version integer NOT NULL CHECK (schema_version > 0),
    source_locale text NOT NULL,
    source_data jsonb NOT NULL CHECK (jsonb_typeof(source_data) = 'object'),
    content_hash bytea NOT NULL CHECK (octet_length(content_hash) = 32),
    logo_file_id uuid,
    created_by uuid REFERENCES public.app_users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (brand_id, id),
    UNIQUE (brand_id, subject_id, id),
    UNIQUE (brand_id, subject_id, revision_no),
    FOREIGN KEY (brand_id, subject_id) REFERENCES public.content_subjects (brand_id, id),
    FOREIGN KEY (brand_id, subject_id, parent_revision_id) REFERENCES public.content_revisions (brand_id, subject_id, id),
    FOREIGN KEY (brand_id, logo_file_id) REFERENCES public.brand_logo_files (brand_id, id),
    CHECK (parent_revision_id IS DISTINCT FROM id)
);

ALTER TABLE public.content_subjects
    ADD FOREIGN KEY (brand_id, id, draft_revision_id) REFERENCES public.content_revisions (brand_id, subject_id, id),
    ADD FOREIGN KEY (brand_id, id, effective_revision_id) REFERENCES public.content_revisions (brand_id, subject_id, id);

CREATE TABLE public.brand_create_requests (
    actor_id uuid NOT NULL REFERENCES public.app_users (id),
    request_key text NOT NULL CHECK (request_key COLLATE "C" ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    response_data jsonb NOT NULL CHECK (jsonb_typeof(response_data) = 'object'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (actor_id, request_key)
);

CREATE TEMP TABLE initial_brand_configuration
    (code text PRIMARY KEY, official_url text NOT NULL, host text NOT NULL, color text NOT NULL) ON COMMIT DROP;

INSERT INTO initial_brand_configuration
VALUES ('charmast', 'https://charmast.com', 'service.charmast.com', '#46BDCB'),
       ('vrurc', 'https://vrurcpower.com', 'service.vrurcpower.com', '#2189ff'),
       ('veger', 'https://vegerpower.com', 'service.vegerpower.com', '#0FA0FA'),
       ('orfeika', 'https://orfeika.com', 'service.orfeika.com', '#1B489B'),
       ('coowisty', 'https://coowisty.com', 'service.coowisty.com', '#df581e'),
       ('viyisi', 'https://viyisilife.com', 'service.viyisilife.com', '#000000');

INSERT INTO public.brand_domains (brand_id, host, official_site_url)
SELECT w.id, c.host, c.official_url
FROM public.brand_workspaces AS w JOIN initial_brand_configuration AS c ON c.code = w.code;

WITH subjects AS (
    INSERT INTO public.content_subjects (brand_id, subject_kind)
    SELECT id, 'brand_template' FROM public.brand_workspaces
    RETURNING id, brand_id
), initial_documents AS (
    SELECT s.id AS subject_id, s.brand_id, jsonb_build_object(
        'summary', '{}'::jsonb, 'blocks', '[]'::jsonb, 'fields', '[]'::jsonb, 'attachments', '[]'::jsonb,
        'theme', jsonb_build_object(
            'public_brand_name', c.code, 'official_website_url', c.official_url, 'logo_slot_key', NULL,
            'palette', jsonb_build_object('primary', c.color)
        )
    ) AS document
    FROM subjects AS s
    JOIN public.brand_workspaces AS w ON w.id = s.brand_id
    LEFT JOIN initial_brand_configuration AS c ON c.code = w.code
)
INSERT INTO public.content_revisions
    (brand_id, subject_id, revision_no, revision_kind, schema_version, source_locale, source_data, content_hash)
SELECT brand_id, subject_id, 1, 'draft', 1, 'en', document, sha256(convert_to(document::text, 'UTF8'))
FROM initial_documents;

UPDATE public.content_subjects AS s
SET draft_revision_id = r.id, draft_version = 1
FROM public.content_revisions AS r
WHERE r.subject_id = s.id AND r.revision_no = 1;

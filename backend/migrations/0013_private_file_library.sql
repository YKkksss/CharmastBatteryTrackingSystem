CREATE TABLE public.file_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code text NOT NULL UNIQUE CHECK (code ~ '^[a-z0-9_]+$'),
    display_name text NOT NULL CHECK (length(btrim(display_name)) BETWEEN 1 AND 120),
    sort_order integer NOT NULL DEFAULT 0,
    active boolean NOT NULL DEFAULT true
);

INSERT INTO public.file_categories (code, display_name, sort_order) VALUES
    ('ul2054', 'UL 2054', 10), ('iec62133', 'IEC 62133', 20), ('msds', 'MSDS', 30),
    ('reach_svhc', 'REACH/SVHC', 40), ('un383_report', 'UN38.3 测试报告', 50),
    ('un383_summary', 'UN38.3 测试概要', 60), ('road_test', '道路测试', 70),
    ('battery_directive', '电池指令报告', 80), ('drop_test', '跌落', 90),
    ('stacking', '堆码', 100), ('sea_transport', '海运', 110),
    ('hazard_classification', '货物危险特性分类鉴别', 120), ('air_transport', '空运', 130),
    ('eu_declaration', '欧盟符合性声明', 140), ('rail_test', '铁路测试', 150),
    ('hazard_label', '危险信息公示标签', 160), ('manual', '说明书', 170),
    ('product_image', '产品图片', 180), ('symbol', '符号图片', 190),
    ('logo', 'Logo', 200), ('favicon', 'favicon', 210), ('other', '其他资料', 220);

CREATE TABLE public.file_blobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    sha256 bytea NOT NULL UNIQUE CHECK (octet_length(sha256) = 32),
    byte_size bigint NOT NULL CHECK (byte_size > 0),
    media_type text NOT NULL CHECK (media_type IN ('application/pdf', 'image/png', 'image/jpeg', 'image/webp', 'image/gif')),
    storage_key text NOT NULL UNIQUE CHECK (
        storage_key = 'blobs/' || left(encode(sha256, 'hex'), 2) || '/' || encode(sha256, 'hex')
    ),
    state text NOT NULL DEFAULT 'ready' CHECK (state IN ('ready', 'deleting')),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE public.library_files (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    category_id uuid NOT NULL REFERENCES public.file_categories (id),
    display_name text NOT NULL CHECK (length(btrim(display_name)) BETWEEN 1 AND 160),
    created_by uuid NOT NULL REFERENCES public.app_users (id),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    trashed_at timestamptz,
    trashed_by uuid REFERENCES public.app_users (id),
    CHECK ((trashed_at IS NULL) = (trashed_by IS NULL))
);

CREATE INDEX library_files_active_idx ON public.library_files (owner_brand_id, category_id, id)
WHERE trashed_at IS NULL;
CREATE INDEX library_files_recent_idx ON public.library_files (created_at DESC, id) WHERE trashed_at IS NULL;

CREATE TABLE public.file_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    file_id uuid NOT NULL REFERENCES public.library_files (id),
    version_no integer NOT NULL CHECK (version_no > 0),
    version_label text CHECK (length(btrim(version_label)) BETWEEN 1 AND 80),
    blob_id uuid NOT NULL REFERENCES public.file_blobs (id),
    original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),
    uploaded_by uuid NOT NULL REFERENCES public.app_users (id),
    uploaded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    trashed_at timestamptz,
    trashed_by uuid REFERENCES public.app_users (id),
    CHECK ((trashed_at IS NULL) = (trashed_by IS NULL)),
    UNIQUE (file_id, version_no),
    UNIQUE (file_id, id)
);

CREATE INDEX file_versions_blob_idx ON public.file_versions (blob_id, file_id);

CREATE TABLE public.file_brand_grants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_id uuid NOT NULL REFERENCES public.brand_workspaces (id),
    file_version_id uuid NOT NULL REFERENCES public.file_versions (id),
    basis text NOT NULL DEFAULT 'owner' CHECK (basis IN ('owner', 'admin_confirmed')),
    granted_by uuid NOT NULL REFERENCES public.app_users (id),
    granted_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reason text,
    revocation_requested_at timestamptz,
    revoked_at timestamptz,
    revoked_by uuid REFERENCES public.app_users (id),
    lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL)),
    CHECK (basis = 'owner' OR NULLIF(btrim(reason), '') IS NOT NULL),
    UNIQUE (brand_id, file_version_id, id)
);

CREATE UNIQUE INDEX file_brand_grants_current_idx
ON public.file_brand_grants (file_version_id, brand_id) WHERE revoked_at IS NULL;

CREATE FUNCTION public.guard_file_owner_grant() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.basis = 'owner' AND NOT EXISTS (
        SELECT 1 FROM public.file_versions v JOIN public.library_files f ON f.id = v.file_id
        WHERE v.id = NEW.file_version_id AND f.owner_brand_id = NEW.brand_id
    ) THEN
        RAISE EXCEPTION '本品牌授权需与文件所属品牌一致' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER file_owner_grant_guard BEFORE INSERT OR UPDATE OF brand_id, file_version_id, basis
ON public.file_brand_grants FOR EACH ROW EXECUTE FUNCTION public.guard_file_owner_grant();

CREATE TABLE public.file_upload_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id uuid NOT NULL REFERENCES public.app_users (id),
    request_key text NOT NULL CHECK (request_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    request_hash bytea NOT NULL CHECK (octet_length(request_hash) = 32),
    purpose text NOT NULL CHECK (purpose = 'library'),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','uploaded','verifying','ready','failed','consumed','expired')),
    original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),
    declared_media_type text NOT NULL,
    declared_byte_size bigint NOT NULL CHECK (declared_byte_size > 0),
    declared_sha256 bytea CHECK (octet_length(declared_sha256) = 32),
    received_sha256 bytea CHECK (octet_length(received_sha256) = 32),
    transfer_token uuid,
    transfer_until timestamptz,
    verify_job_id uuid UNIQUE REFERENCES public.background_jobs (id),
    complete_key text CHECK (complete_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    media_type text,
    error text,
    consume_key text CHECK (consume_key ~ '^[A-Za-z0-9._:-]{1,128}$'),
    consume_hash bytea CHECK (octet_length(consume_hash) = 32),
    consumed_file_id uuid REFERENCES public.library_files (id),
    consumed_version_id uuid,
    consumed_reused_blob boolean,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL,
    staging_cleaned_at timestamptz,
    CHECK ((transfer_token IS NULL) = (transfer_until IS NULL)),
    CHECK ((verify_job_id IS NULL) = (complete_key IS NULL)),
    CHECK (num_nonnulls(consume_key, consume_hash, consumed_file_id, consumed_version_id, consumed_reused_blob) IN (0, 5)),
    FOREIGN KEY (consumed_file_id, consumed_version_id) REFERENCES public.file_versions (file_id, id),
    UNIQUE (actor_id, request_key),
    UNIQUE (actor_id, consume_key)
);

CREATE INDEX file_upload_sessions_active_idx ON public.file_upload_sessions (expires_at, actor_id)
WHERE status IN ('pending','uploaded','verifying','ready');

CREATE INDEX file_upload_sessions_cleanup_idx ON public.file_upload_sessions (expires_at, id)
WHERE staging_cleaned_at IS NULL;

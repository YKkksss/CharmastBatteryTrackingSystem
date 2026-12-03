CREATE TABLE public.app_users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    login_email text NOT NULL UNIQUE CHECK (login_email = lower(btrim(login_email)) AND length(login_email) BETWEEN 3 AND 254),
    display_name text NOT NULL CHECK (length(btrim(display_name)) BETWEEN 1 AND 120),
    role text NOT NULL CHECK (role IN ('admin', 'editor')),
    status text NOT NULL CHECK (status IN ('invited', 'active', 'disabled')),
    password_hash text,
    auth_version bigint NOT NULL DEFAULT 1 CHECK (auth_version > 0),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    disabled_at timestamptz,
    CHECK (status <> 'active' OR password_hash IS NOT NULL),
    CHECK ((status = 'disabled') = (disabled_at IS NOT NULL))
);

CREATE TABLE public.user_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.app_users (id),
    token_digest bytea NOT NULL UNIQUE CHECK (octet_length(token_digest) = 32),
    auth_version bigint NOT NULL CHECK (auth_version > 0),
    mfa_verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at > created_at)
);

CREATE INDEX user_sessions_user_idx ON public.user_sessions (user_id, created_at DESC);
CREATE INDEX user_sessions_expires_idx ON public.user_sessions (expires_at);

CREATE TABLE public.auth_login_limits (
    bucket text NOT NULL,
    window_start timestamptz NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0),
    PRIMARY KEY (bucket, window_start)
);

CREATE INDEX auth_login_limits_window_idx ON public.auth_login_limits (window_start);

CREATE TABLE public.audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor_id uuid REFERENCES public.app_users (id),
    actor_kind text NOT NULL CHECK (actor_kind IN ('employee', 'worker', 'system')),
    actor_snapshot text NOT NULL,
    brand_id uuid REFERENCES public.brand_workspaces (id),
    object_kind text NOT NULL,
    object_id text NOT NULL,
    action text NOT NULL,
    outcome text NOT NULL,
    changes jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(changes) = 'object'),
    reason text,
    correlation_id uuid NOT NULL
);

CREATE INDEX audit_events_brand_idx ON public.audit_events (brand_id, occurred_at DESC);
CREATE INDEX audit_events_object_idx ON public.audit_events (object_kind, object_id, occurred_at DESC);
CREATE INDEX audit_events_actor_idx ON public.audit_events (actor_id, occurred_at DESC);
CREATE INDEX audit_events_correlation_idx ON public.audit_events (correlation_id);

CREATE UNLOGGED TABLE public.super_admin_transfer_challenges (
    user_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
    method text NOT NULL CHECK (method IN ('email', 'password')),
    session_id uuid NOT NULL REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    target_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
    target_version bigint NOT NULL,
    target_auth_version bigint NOT NULL,
    challenge_digest bytea NOT NULL UNIQUE,
    email_digest bytea,
    code_digest bytea,
    private_key bytea,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 5),
    delivered boolean NOT NULL DEFAULT false,
    PRIMARY KEY (user_id, method),
    CHECK (target_id <> user_id),
    CHECK ((method = 'email' AND email_digest IS NOT NULL AND code_digest IS NOT NULL AND private_key IS NULL)
        OR (method = 'password' AND email_digest IS NULL AND code_digest IS NULL AND private_key IS NOT NULL))
);

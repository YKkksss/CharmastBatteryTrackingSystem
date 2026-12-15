CREATE UNIQUE INDEX app_users_email_unique ON public.app_users (lower(btrim(email)))
    WHERE email IS NOT NULL AND btrim(email) <> '';

CREATE TABLE public.email_login_challenges (
    user_id uuid PRIMARY KEY REFERENCES public.app_users(id) ON DELETE CASCADE,
    auth_version bigint NOT NULL,
    email_digest bytea NOT NULL,
    browser_digest bytea NOT NULL,
    challenge_digest bytea NOT NULL UNIQUE,
    code_digest bytea NOT NULL,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 5),
    requested_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    delivered boolean NOT NULL DEFAULT false
);

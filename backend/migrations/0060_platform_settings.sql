CREATE TABLE public.platform_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    version bigint NOT NULL DEFAULT 1,
    appearance jsonb NOT NULL DEFAULT '{}',
    policy jsonb NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO public.platform_settings DEFAULT VALUES;

CREATE TABLE public.staff_invitations (
    email text PRIMARY KEY,
    token_digest bytea NOT NULL UNIQUE,
    issued_by uuid NOT NULL REFERENCES public.app_users(id),
    expires_at timestamptz NOT NULL
);

CREATE TABLE public.registration_challenges (
    email text PRIMARY KEY,
    browser_digest bytea NOT NULL,
    invitation bytea,
    challenge_digest bytea NOT NULL UNIQUE,
    code_digest bytea NOT NULL,
    failures smallint NOT NULL DEFAULT 0,
    requested_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    delivered boolean NOT NULL DEFAULT false
);

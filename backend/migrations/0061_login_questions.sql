CREATE UNLOGGED TABLE public.login_questions (
    token_digest bytea PRIMARY KEY,
    browser_digest bytea NOT NULL,
    purpose text NOT NULL CHECK (purpose IN ('password', 'email')),
    answer smallint NOT NULL,
    private_key bytea,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '3 minutes')
);
CREATE INDEX login_questions_expiry ON public.login_questions (expires_at);

CREATE TABLE public.login_email_cooldowns (
    address bytea PRIMARY KEY,
    requested_at timestamptz NOT NULL
);

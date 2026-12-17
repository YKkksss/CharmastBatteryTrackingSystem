ALTER TABLE public.login_questions DROP CONSTRAINT login_questions_purpose_check;
ALTER TABLE public.login_questions ADD CONSTRAINT login_questions_purpose_check
    CHECK (purpose IN ('password', 'email', 'register', 'reset'));

CREATE UNLOGGED TABLE public.password_reset_challenges (
    challenge_digest bytea PRIMARY KEY,
    email_digest bytea NOT NULL,
    browser_digest bytea NOT NULL,
    user_id uuid REFERENCES public.app_users(id) ON DELETE CASCADE,
    auth_version bigint,
    code_digest bytea NOT NULL,
    private_key bytea,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 5),
    delivered boolean NOT NULL DEFAULT false
);
CREATE INDEX password_reset_address ON public.password_reset_challenges (email_digest, requested_at);
CREATE INDEX password_reset_cleanup ON public.password_reset_challenges (requested_at);

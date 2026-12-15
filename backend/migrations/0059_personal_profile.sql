ALTER TABLE public.app_users ADD COLUMN avatar text;

CREATE TABLE public.email_binding_challenges (
    user_id uuid PRIMARY KEY REFERENCES public.app_users(id) ON DELETE CASCADE,
    session_id uuid NOT NULL REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    previous_email text,
    target_email text NOT NULL,
    challenge_digest bytea NOT NULL UNIQUE,
    code_digest bytea NOT NULL,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 5),
    requested_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    delivered boolean NOT NULL DEFAULT false
);

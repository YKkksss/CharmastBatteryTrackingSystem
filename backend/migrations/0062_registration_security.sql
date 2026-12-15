ALTER TABLE public.login_questions DROP CONSTRAINT login_questions_purpose_check;
ALTER TABLE public.login_questions ADD CONSTRAINT login_questions_purpose_check
    CHECK (purpose IN ('password', 'email', 'register'));
ALTER TABLE public.registration_challenges ADD COLUMN private_key bytea;

ALTER TABLE public.app_users ADD COLUMN username text;

WITH candidates AS (
    SELECT id, split_part(login_email, '@', 1) AS candidate
    FROM public.app_users
    WHERE strpos(login_email, '@') > 1
), counted AS (
    SELECT id, candidate, count(*) OVER (PARTITION BY candidate) AS occurrences
    FROM candidates
)
UPDATE public.app_users AS target
SET username = counted.candidate
FROM counted
WHERE target.id = counted.id
  AND counted.occurrences = 1
  AND counted.candidate COLLATE "C" ~ '^[a-z0-9][a-z0-9._-]{2,63}$'
  AND counted.candidate COLLATE "C" !~ '^migrated-[0-9a-f]{32}$';

UPDATE public.app_users
SET username = 'migrated-' || replace(id::text, '-', '')
WHERE username IS NULL;

ALTER TABLE public.app_users
    ALTER COLUMN username SET NOT NULL,
    ADD CONSTRAINT app_users_username_check CHECK (username COLLATE "C" ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
    ADD CONSTRAINT app_users_username_key UNIQUE (username),
    DROP COLUMN login_email;

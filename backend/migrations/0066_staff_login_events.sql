CREATE TABLE public.staff_login_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    account varchar(254) NOT NULL CHECK (account <> ''),
    method text NOT NULL CHECK (method IN ('password', 'email_code')),
    outcome text NOT NULL CHECK (outcome IN ('success', 'failure')),
    ip inet,
    region text NOT NULL CHECK (region = 'unknown' OR region ~ '^[A-Z]{2}$'),
    browser text NOT NULL,
    device text NOT NULL
);

CREATE INDEX staff_login_events_time_idx ON public.staff_login_events (occurred_at DESC, id DESC);

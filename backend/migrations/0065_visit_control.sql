ALTER TABLE public.visit_statistics_settings
    ADD COLUMN enabled boolean NOT NULL DEFAULT true,
    ADD COLUMN collector_at timestamptz,
    ADD COLUMN collecting boolean NOT NULL DEFAULT false,
    ADD COLUMN geo_ready boolean NOT NULL DEFAULT false;

CREATE TABLE public.visit_statistics_pauses (
    paused_at timestamptz PRIMARY KEY DEFAULT clock_timestamp(),
    resumed_at timestamptz
);

CREATE UNIQUE INDEX visit_one_pause ON public.visit_statistics_pauses ((true)) WHERE resumed_at IS NULL;

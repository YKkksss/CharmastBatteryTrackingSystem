ALTER TABLE public.brand_workspaces
    ADD COLUMN description text,
    ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    ADD COLUMN lock_version bigint NOT NULL DEFAULT 1 CHECK (lock_version > 0),
    ADD COLUMN updated_by uuid REFERENCES public.app_users (id),
    ADD COLUMN updated_at timestamptz;

UPDATE public.brand_workspaces SET updated_at = created_at;

ALTER TABLE public.brand_workspaces
    ALTER COLUMN updated_at SET DEFAULT CURRENT_TIMESTAMP,
    ALTER COLUMN updated_at SET NOT NULL;

INSERT INTO public.brand_workspaces (code, internal_name)
VALUES ('charmast', 'charmast'),
       ('vrurc', 'vrurc'),
       ('veger', 'veger'),
       ('orfeika', 'orfeika'),
       ('coowisty', 'coowisty'),
       ('viyisi', 'viyisi')
ON CONFLICT (code) DO NOTHING;

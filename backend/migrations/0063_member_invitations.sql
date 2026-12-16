ALTER TABLE public.staff_invitations
    DROP CONSTRAINT staff_invitations_pkey,
    ALTER COLUMN email DROP NOT NULL,
    ADD COLUMN id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ADD COLUMN role text NOT NULL DEFAULT 'editor' CHECK (role IN ('editor', 'admin')),
    ADD COLUMN created_at timestamptz,
    ADD COLUMN link_prefix text,
    ADD COLUMN revoked_at timestamptz,
    ADD COLUMN used_at timestamptz,
    ADD COLUMN used_by uuid REFERENCES public.app_users(id),
    ADD COLUMN delivery text NOT NULL DEFAULT 'none' CHECK (delivery IN ('none', 'sending', 'sent', 'failed')),
    ADD CONSTRAINT invitation_final_state CHECK (used_at IS NULL OR revoked_at IS NULL);
ALTER TABLE public.staff_invitations ALTER COLUMN created_at SET DEFAULT clock_timestamp();
CREATE INDEX staff_invitation_history ON public.staff_invitations (created_at DESC NULLS LAST, id DESC);
CREATE INDEX staff_invitation_email ON public.staff_invitations (email)
    WHERE used_at IS NULL AND revoked_at IS NULL;

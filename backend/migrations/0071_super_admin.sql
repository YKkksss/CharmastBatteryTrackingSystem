ALTER TABLE public.app_users
    DROP CONSTRAINT app_users_role_check,
    ADD CONSTRAINT app_users_role_check CHECK (role IN ('super_admin', 'admin', 'editor')),
    ADD CONSTRAINT app_users_super_admin_active CHECK (role <> 'super_admin' OR status = 'active');

CREATE UNIQUE INDEX app_users_one_super_admin ON public.app_users (role)
    WHERE role = 'super_admin';

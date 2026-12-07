ALTER TABLE public.app_users
    ADD COLUMN page_permissions text[],
    ADD CONSTRAINT app_users_page_permissions_no_nulls
        CHECK (array_position(page_permissions, NULL::text) IS NULL);

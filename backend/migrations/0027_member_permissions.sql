ALTER TABLE public.app_users
    ADD COLUMN operation_permissions text[],
    ADD COLUMN permissions_version bigint NOT NULL DEFAULT 1 CHECK (permissions_version > 0),
    ADD CONSTRAINT app_users_operation_permissions_no_nulls
        CHECK (array_position(operation_permissions, NULL::text) IS NULL);

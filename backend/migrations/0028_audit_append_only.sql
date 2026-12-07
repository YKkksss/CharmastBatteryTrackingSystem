CREATE FUNCTION public.reject_audit_event_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '审计记录只能追加' USING ERRCODE = '42501';
END;
$$;

CREATE TRIGGER audit_events_append_only
BEFORE UPDATE OR DELETE OR TRUNCATE ON public.audit_events
FOR EACH STATEMENT EXECUTE FUNCTION public.reject_audit_event_mutation();

ALTER TABLE public.audit_events ENABLE ALWAYS TRIGGER audit_events_append_only;

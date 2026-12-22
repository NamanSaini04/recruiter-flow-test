CREATE TABLE public.talent_application_assessment_contexts (
    application_id uuid PRIMARY KEY
        REFERENCES public.talent_applications(id)
        ON DELETE CASCADE,

    competency_revision integer NOT NULL
        CHECK (competency_revision >= 0),

    screening_revision integer NOT NULL
        CHECK (screening_revision > 0),

    competency_framework jsonb NOT NULL
        CHECK (
            public.valid_competency_framework(
                competency_framework
            ) IS TRUE
        ),

    screening_questionnaire jsonb NOT NULL
        CHECK (
            public.valid_screening_questionnaire(
                screening_questionnaire
            ) IS TRUE
        ),

    captured_at timestamptz NOT NULL
        DEFAULT now()
);


ALTER TABLE public.talent_application_assessment_contexts
ENABLE ROW LEVEL SECURITY;


REVOKE ALL
ON public.talent_application_assessment_contexts
FROM PUBLIC, anon, authenticated, service_role;


CREATE FUNCTION public.capture_application_assessment_context()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_role public.talent_roles%ROWTYPE;
BEGIN
    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = NEW.job_id
    FOR SHARE;

    IF NOT FOUND
        OR v_role.status IS DISTINCT FROM 'Active'
    THEN
        RAISE SQLSTATE 'PT409'
        USING MESSAGE = 'Assessment context unavailable.';
    END IF;

    PERFORM public.require_current_screening(v_role);

    IF v_role.screening_approved_at IS NULL
        OR v_role.screening_approved_by
            IS DISTINCT FROM v_role.owner_id
        OR NEW.screening_revision
            IS DISTINCT FROM v_role.screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
        USING MESSAGE = 'Assessment criteria changed.';
    END IF;

    INSERT INTO public.talent_application_assessment_contexts (
        application_id,
        competency_revision,
        screening_revision,
        competency_framework,
        screening_questionnaire
    )
    VALUES (
        NEW.id,
        v_role.competency_revision,
        v_role.screening_revision,
        v_role.competency_framework,
        v_role.screening_questionnaire
    );

    RETURN NEW;
END;
$$;


CREATE TRIGGER capture_application_assessment_context
AFTER INSERT
ON public.talent_applications
FOR EACH ROW
EXECUTE FUNCTION
    public.capture_application_assessment_context();


REVOKE ALL
ON FUNCTION public.capture_application_assessment_context()
FROM PUBLIC, anon, authenticated, service_role;
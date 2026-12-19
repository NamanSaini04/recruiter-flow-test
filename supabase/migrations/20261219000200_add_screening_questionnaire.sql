ALTER TABLE public.talent_roles
    ADD COLUMN screening_questionnaire jsonb,
    ADD COLUMN screening_competency_revision integer,
    ADD COLUMN screening_revision integer NOT NULL DEFAULT 0,
    ADD COLUMN screening_approved_at timestamptz,
    ADD COLUMN screening_approved_by uuid;


ALTER TABLE public.talent_roles
    ADD CONSTRAINT talent_roles_screening_revision_check
    CHECK (screening_revision >= 0);


ALTER TABLE public.talent_roles
    ADD CONSTRAINT talent_roles_screening_source_check
    CHECK (
        (
            screening_questionnaire IS NULL
            AND screening_competency_revision IS NULL
        )
        OR
        (
            screening_questionnaire IS NOT NULL
            AND jsonb_typeof(screening_questionnaire) = 'object'
            AND screening_competency_revision IS NOT NULL
            AND screening_competency_revision >= 0
            AND screening_competency_revision <= competency_revision
            AND screening_revision > 0
        )
    );


ALTER TABLE public.talent_roles
    ADD CONSTRAINT talent_roles_screening_approval_check
    CHECK (
        (
            screening_approved_at IS NULL
            AND screening_approved_by IS NULL
        )
        OR
        (
            screening_approved_at IS NOT NULL
            AND screening_approved_by IS NOT NULL
            AND screening_approved_by = owner_id
            AND screening_questionnaire IS NOT NULL
            AND screening_competency_revision IS NOT NULL
            AND screening_competency_revision = competency_revision
            AND competency_approved_at IS NOT NULL
            AND competency_approved_by IS NOT NULL
            AND competency_approved_by = owner_id
        )
    );

REVOKE INSERT (
    screening_questionnaire,
    screening_competency_revision,
    screening_revision,
    screening_approved_at,
    screening_approved_by
),
UPDATE (
    screening_questionnaire,
    screening_competency_revision,
    screening_revision,
    screening_approved_at,
    screening_approved_by
)
ON TABLE public.talent_roles
FROM PUBLIC, anon, authenticated;


GRANT SELECT (
    screening_questionnaire,
    screening_competency_revision,
    screening_revision,
    screening_approved_at,
    screening_approved_by
)
ON TABLE public.talent_roles
TO authenticated;


DO $$
DECLARE
    role_name text;
    column_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated']
    LOOP
        FOREACH column_name IN ARRAY ARRAY[
            'screening_questionnaire',
            'screening_competency_revision',
            'screening_revision',
            'screening_approved_at',
            'screening_approved_by'
        ]
        LOOP
            IF has_column_privilege(
                role_name,
                'public.talent_roles',
                column_name,
                'INSERT'
            )
            OR has_column_privilege(
                role_name,
                'public.talent_roles',
                column_name,
                'UPDATE'
            )
            THEN
                RAISE EXCEPTION
                    'Unexpected screening write privilege: %, %',
                    role_name,
                    column_name;
            END IF;
        END LOOP;
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.invalidate_competency_approval()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF ROW(
        NEW.title,
        NEW.location,
        NEW.department,
        NEW.seniority_tier,
        NEW.employment_type,
        NEW.job_description,
        NEW.hiring_manager_notes,
        NEW.jd_requirements,
        NEW.competency_framework
    ) IS DISTINCT FROM ROW(
        OLD.title,
        OLD.location,
        OLD.department,
        OLD.seniority_tier,
        OLD.employment_type,
        OLD.job_description,
        OLD.hiring_manager_notes,
        OLD.jd_requirements,
        OLD.competency_framework
    )
    THEN
        NEW.competency_revision =
            OLD.competency_revision + 1;

        NEW.competency_approved_at = NULL;
        NEW.competency_approved_by = NULL;
    END IF;


    IF NEW.competency_revision
        IS DISTINCT FROM OLD.competency_revision

        OR NEW.competency_approved_at
        IS DISTINCT FROM OLD.competency_approved_at

        OR NEW.competency_approved_by
        IS DISTINCT FROM OLD.competency_approved_by
    THEN
        NEW.screening_approved_at = NULL;
        NEW.screening_approved_by = NULL;
    END IF;


    IF ROW(
        NEW.screening_questionnaire,
        NEW.screening_competency_revision
    ) IS DISTINCT FROM ROW(
        OLD.screening_questionnaire,
        OLD.screening_competency_revision
    )
    THEN
        NEW.screening_revision =
            OLD.screening_revision + 1;

        NEW.screening_approved_at = NULL;
        NEW.screening_approved_by = NULL;
    END IF;

    RETURN NEW;
END;
$$;


REVOKE ALL
ON FUNCTION public.invalidate_competency_approval()
FROM PUBLIC, anon, authenticated;


CREATE FUNCTION public.valid_screening_questionnaire(
    p_value jsonb
)
RETURNS boolean
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    item jsonb;
    field_name text;
    field_text text;
    field_limit integer;
    normalized_question text;
    seen_questions text[] := ARRAY[]::text[];
BEGIN
    IF jsonb_typeof(p_value) IS DISTINCT FROM 'object' THEN
        RETURN false;
    END IF;

    IF (p_value - 'questions') <> '{}'::jsonb THEN
        RETURN false;
    END IF;

    IF jsonb_typeof(p_value->'questions')
        IS DISTINCT FROM 'array'
    THEN
        RETURN false;
    END IF;

    IF jsonb_array_length(p_value->'questions')
        NOT BETWEEN 1 AND 20
    THEN
        RETURN false;
    END IF;

    FOR item IN
        SELECT value
        FROM jsonb_array_elements(p_value->'questions')
    LOOP
        IF jsonb_typeof(item) IS DISTINCT FROM 'object' THEN
            RETURN false;
        END IF;

        IF (
            item - ARRAY[
                'competency_name',
                'question',
                'evaluation_guidance'
            ]::text[]
        ) <> '{}'::jsonb THEN
            RETURN false;
        END IF;

        FOREACH field_name IN ARRAY ARRAY[
            'competency_name',
            'question',
            'evaluation_guidance'
        ]
        LOOP
            IF jsonb_typeof(item->field_name)
                IS DISTINCT FROM 'string'
            THEN
                RETURN false;
            END IF;

            field_text := item->>field_name;

            field_limit := CASE field_name
                WHEN 'competency_name' THEN 120
                WHEN 'question' THEN 500
                ELSE 1000
            END;

            IF char_length(field_text)
                NOT BETWEEN 1 AND field_limit
            THEN
                RETURN false;
            END IF;

            IF field_text <> regexp_replace(
                field_text,
                '^[[:space:]]+|[[:space:]]+$',
                '',
                'g'
            ) THEN
                RETURN false;
            END IF;
        END LOOP;

        normalized_question := lower(
            regexp_replace(
                item->>'question',
                '[[:space:]]+',
                ' ',
                'g'
            )
        );

        IF normalized_question = ANY(seen_questions) THEN
            RETURN false;
        END IF;

        seen_questions := array_append(
            seen_questions,
            normalized_question
        );
    END LOOP;

    RETURN true;
END;
$$;


REVOKE ALL
ON FUNCTION public.valid_screening_questionnaire(jsonb)
FROM PUBLIC, anon;


GRANT EXECUTE
ON FUNCTION public.valid_screening_questionnaire(jsonb)
TO authenticated, service_role;


ALTER TABLE public.talent_roles
    ADD CONSTRAINT talent_roles_screening_content_check
    CHECK (
        screening_questionnaire IS NULL
        OR public.valid_screening_questionnaire(
            screening_questionnaire
        ) IS TRUE
    );

    CREATE FUNCTION public.save_screening_questionnaire(
    p_client_id uuid,
    p_job_id uuid,
    p_expected_competency_revision integer,
    p_expected_screening_revision integer,
    p_questionnaire jsonb
)
RETURNS SETOF public.talent_roles
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_owner uuid := auth.uid();
    v_role public.talent_roles%ROWTYPE;
BEGIN
    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Authentication required.';
    END IF;

    IF p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 0
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid revision.';
    END IF;

    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
            USING MESSAGE = 'Requisition unavailable.';
    END IF;

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Only draft requisitions can be edited.';
    END IF;

    IF v_role.competency_revision
        <> p_expected_competency_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Competency framework changed.';
    END IF;

    IF v_role.screening_revision
        <> p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening questionnaire changed.';
    END IF;

    IF v_role.competency_approved_at IS NULL
        OR v_role.competency_approved_by
            IS DISTINCT FROM v_owner
        OR public.valid_competency_framework(
            v_role.competency_framework
        ) IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Approve the competency framework first.';
    END IF;

    IF public.valid_screening_questionnaire(
        p_questionnaire
    ) IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid screening questionnaire.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            p_questionnaire->'questions'
        ) AS q(item)
        WHERE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                v_role.competency_framework->'competencies'
            ) AS c(item)
            WHERE c.item->>'name'
                = q.item->>'competency_name'
        )
    ) THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Unknown competency in questionnaire.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            v_role.competency_framework->'competencies'
        ) AS c(item)
        WHERE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                p_questionnaire->'questions'
            ) AS q(item)
            WHERE q.item->>'competency_name'
                = c.item->>'name'
        )
    ) THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Every competency requires a screening question.';
    END IF;

    IF v_role.screening_questionnaire
        IS NOT DISTINCT FROM p_questionnaire

        AND v_role.screening_competency_revision
        IS NOT DISTINCT FROM p_expected_competency_revision
    THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    IF v_role.screening_revision = 2147483647 THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening revision limit reached.';
    END IF;

    UPDATE public.talent_roles AS r
    SET
        screening_questionnaire = p_questionnaire,
        screening_competency_revision =
            p_expected_competency_revision
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$$;


REVOKE ALL
ON FUNCTION public.save_screening_questionnaire(
    uuid,
    uuid,
    integer,
    integer,
    jsonb
)
FROM PUBLIC, anon, authenticated;


GRANT EXECUTE
ON FUNCTION public.save_screening_questionnaire(
    uuid,
    uuid,
    integer,
    integer,
    jsonb
)
TO authenticated;
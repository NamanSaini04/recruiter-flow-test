CREATE TABLE public.talent_application_assessments (
    id uuid PRIMARY KEY,

    application_id uuid NOT NULL
        REFERENCES public.talent_application_assessment_contexts(
            application_id
        )
        ON DELETE CASCADE,

    generated_by uuid NOT NULL,

    model_id text NOT NULL
        CHECK (
            char_length(btrim(model_id))
            BETWEEN 1 AND 120
        ),

    rubric_version text NOT NULL
        CHECK (
            char_length(btrim(rubric_version))
            BETWEEN 1 AND 64
        ),

    assessment_result jsonb NOT NULL
        CHECK (
            CASE
                WHEN jsonb_typeof(assessment_result) = 'object'
                    AND jsonb_typeof(
                        assessment_result -> 'competencies'
                    ) = 'array'
                THEN
                    jsonb_array_length(
                        assessment_result -> 'competencies'
                    ) BETWEEN 1 AND 10
                    AND (
                        assessment_result - 'competencies'
                    ) = '{}'::jsonb
                ELSE FALSE
            END
        ),

    overall_score numeric(5,2)
        CHECK (
            overall_score BETWEEN 0 AND 100
        ),

    coverage numeric(5,2) NOT NULL
        CHECK (
            coverage BETWEEN 0 AND 100
        ),

    cv_text_available boolean NOT NULL,

    generated_at timestamptz NOT NULL
        DEFAULT now(),

    CONSTRAINT assessment_score_coverage_consistency
        CHECK (
            (
                coverage = 100
                AND overall_score IS NOT NULL
            )
            OR (
                coverage < 100
                AND overall_score IS NULL
            )
        )
);


ALTER TABLE public.talent_application_assessments
ENABLE ROW LEVEL SECURITY;


REVOKE ALL
ON public.talent_application_assessments
FROM PUBLIC, anon, authenticated, service_role;


CREATE INDEX talent_application_assessments_history_idx
ON public.talent_application_assessments (
    application_id,
    generated_at DESC,
    id DESC
);
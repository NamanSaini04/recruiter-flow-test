SET LOCAL ROLE service_role;

DO $$
DECLARE
    f jsonb :=
        current_setting('assessment_test.fixture')::jsonb;

    v_client uuid := (f->>'client_id')::uuid;
    v_job uuid := (f->>'job_id')::uuid;
    v_app uuid := (f->>'application_id')::uuid;
    v_legacy uuid := (f->>'legacy_id')::uuid;

    v_owner uuid :=
        (f->'owner_claims'->>'sub')::uuid;

    v_session uuid :=
        (f->'owner_claims'->>'session_id')::uuid;

    v_comp_rev integer :=
        (f->'expected'->>'competency_revision')::integer;

    v_screen_rev integer :=
        (f->'expected'->>'screening_revision')::integer;

    v_first uuid := gen_random_uuid();
    v_second uuid := gen_random_uuid();

    v_weight integer :=
        (f->'expected'->'competency_framework'
            ->'competencies'->0->>'weight')::integer;

    v_expected_score numeric;

    v_full jsonb;
    v_partial jsonb;

    v_base jsonb;
    v_args jsonb;

    v_case record;
    v_saved record;

BEGIN

    -- Fully scored assessment.
    -- First competency scores 80, remaining competencies score 60.

    SELECT jsonb_build_object(
        'competencies',
        jsonb_agg(
            jsonb_build_object(
                'competency_name', c.item->>'name',

                'score',
                    CASE WHEN c.n = 1 THEN 80 ELSE 60 END,

                'evidence', jsonb_build_array(
                    jsonb_build_object(
                        'source', 'screening',
                        'question_id', q.question_id,
                        'quote', 'Synthetic assessment answer'
                    )
                ),

                'rationale', 'Synthetic assessment result.',
                'missing_evidence', '[]'::jsonb
            )
            ORDER BY c.n
        )
    )
    INTO v_full

    FROM jsonb_array_elements(
        f->'expected'->'competency_framework'->'competencies'
    ) WITH ORDINALITY AS c(item, n)

    CROSS JOIN LATERAL (
        SELECT s.n AS question_id
        FROM jsonb_array_elements(
            f->'expected'->'screening_questionnaire'->'questions'
        ) WITH ORDINALITY AS s(item, n)
        WHERE s.item->>'competency_name' = c.item->>'name'
        ORDER BY s.n
        LIMIT 1
    ) AS q;


    -- Partially scored assessment.
    -- Retain only the first competency score.

    SELECT jsonb_build_object(
        'competencies',
        jsonb_agg(
            CASE
                WHEN n = 1 THEN item
                ELSE item || jsonb_build_object(
                    'score', NULL::integer,
                    'evidence', '[]'::jsonb,
                    'rationale', 'Insufficient evidence.',
                    'missing_evidence',
                        jsonb_build_array('Further evidence required.')
                )
            END
            ORDER BY n
        )
    )
    INTO v_partial
    FROM jsonb_array_elements(
        v_full->'competencies'
    ) WITH ORDINALITY AS c(item, n);


    v_expected_score := round(
        (
            80 * v_weight
            + 60 * (100 - v_weight)
        ) / 100.0,
        2
    );


    v_base := jsonb_build_object(
        'assessment_id', v_first,
        'client_id', v_client,
        'job_id', v_job,
        'application_id', v_app,
        'recruiter_id', v_owner,
        'session_id', v_session,
        'competency_revision', v_comp_rev,
        'screening_revision', v_screen_rev,
        'result', v_full
    );


    FOR v_case IN
        SELECT *
        FROM (
            VALUES

            (
                'Complete assessment',
                '{}'::jsonb,
                NULL::text,
                v_expected_score,
                100::numeric
            ),

            (
                'Partial assessment',
                jsonb_build_object(
                    'assessment_id', v_second,
                    'result', v_partial
                ),
                NULL,
                NULL,
                v_weight::numeric
            ),

            (
                'Identical retry',
                '{}'::jsonb,
                NULL,
                v_expected_score,
                100
            ),

            (
                'Conflicting retry',
                jsonb_build_object('result', v_partial),
                'PT409', NULL, NULL
            ),

            (
                'Wrong client',
                jsonb_build_object(
                    'client_id', gen_random_uuid()
                ),
                'PT404', NULL, NULL
            ),

            (
                'Wrong job',
                jsonb_build_object(
                    'job_id', gen_random_uuid()
                ),
                'PT404', NULL, NULL
            ),

            (
                'Unknown application',
                jsonb_build_object(
                    'application_id', gen_random_uuid()
                ),
                'PT404', NULL, NULL
            ),

            (
                'Different recruiter',
                jsonb_build_object(
                    'recruiter_id',
                        f->'outsider_claims'->>'sub',
                    'session_id',
                        f->'outsider_claims'->>'session_id'
                ),
                'PT404', NULL, NULL
            ),

            (
                'Revoked session',
                jsonb_build_object(
                    'session_id',
                        f->'revoked_claims'->>'session_id'
                ),
                'PT401', NULL, NULL
            ),

            (
                'Expired session',
                jsonb_build_object(
                    'session_id',
                        f->'expired_claims'->>'session_id'
                ),
                'PT401', NULL, NULL
            ),

            (
                'Mismatched session',
                jsonb_build_object(
                    'session_id',
                        f->'outsider_claims'->>'session_id'
                ),
                'PT401', NULL, NULL
            ),

            (
                'Missing assessment context',
                jsonb_build_object(
                    'application_id', v_legacy
                ),
                'PT409', NULL, NULL
            ),

            (
                'Stale competency revision',
                jsonb_build_object(
                    'competency_revision', v_comp_rev + 1
                ),
                'PT409', NULL, NULL
            ),

            (
                'Stale screening revision',
                jsonb_build_object(
                    'screening_revision', v_screen_rev + 1
                ),
                'PT409', NULL, NULL
            ),

            (
                'Null assessment identifier',
                jsonb_build_object(
                    'assessment_id', NULL::uuid
                ),
                'PT422', NULL, NULL
            ),

            (
                'Malformed result',
                jsonb_build_object(
                    'result', '{}'::jsonb
                ),
                'PT422', NULL, NULL
            ),

            (
                'Unknown competency',
                jsonb_build_object(
                    'result',
                    jsonb_set(
                        v_full,
                        '{competencies,0,competency_name}',
                        '"Unknown competency"'::jsonb
                    )
                ),
                'PT422', NULL, NULL
            ),

            (
                'Duplicate competency',
                jsonb_build_object(
                    'result',
                    jsonb_set(
                        v_full,
                        '{competencies,1,competency_name}',
                        v_full #> '{competencies,0,competency_name}'
                    )
                ),
                'PT422', NULL, NULL
            ),

            (
                'Invalid score',
                jsonb_build_object(
                    'result',
                    jsonb_set(
                        v_full,
                        '{competencies,0,score}',
                        '101'::jsonb
                    )
                ),
                'PT422', NULL, NULL
            ),

            (
                'Score without evidence',
                jsonb_build_object(
                    'result',
                    jsonb_set(
                        v_full,
                        '{competencies,0,evidence}',
                        '[]'::jsonb
                    )
                ),
                'PT422', NULL, NULL
            ),

            (
                'Missing score without explanation',
                jsonb_build_object(
                    'result',
                    jsonb_set(
                        v_partial,
                        '{competencies,1,missing_evidence}',
                        '[]'::jsonb
                    )
                ),
                'PT422', NULL, NULL
            )

        ) AS cases (
            label,
            overrides,
            expected_state,
            expected_score,
            expected_coverage
        )

    LOOP

        v_args := v_base || v_case.overrides;

        BEGIN

            SELECT *
            INTO STRICT v_saved
            FROM public.save_application_assessment(
                (v_args->>'assessment_id')::uuid,
                (v_args->>'client_id')::uuid,
                (v_args->>'job_id')::uuid,
                (v_args->>'application_id')::uuid,
                (v_args->>'recruiter_id')::uuid,
                (v_args->>'session_id')::uuid,
                (v_args->>'competency_revision')::integer,
                (v_args->>'screening_revision')::integer,
                'synthetic-test-model',
                'v1-provisional',
                v_args->'result',
                FALSE
            );


            IF v_case.expected_state IS NOT NULL THEN
                RAISE EXCEPTION
                    'Unexpected success: %', v_case.label;
            END IF;


            IF v_saved.id IS DISTINCT FROM
                    (v_args->>'assessment_id')::uuid
                OR v_saved.overall_score IS DISTINCT FROM
                    v_case.expected_score
                OR v_saved.coverage IS DISTINCT FROM
                    v_case.expected_coverage
            THEN
                RAISE EXCEPTION
                    'Unexpected assessment result: %',
                    v_case.label;
            END IF;


        EXCEPTION
            WHEN OTHERS THEN
                IF v_case.expected_state IS NULL
                    OR SQLSTATE IS DISTINCT FROM
                        v_case.expected_state
                THEN
                    RAISE;
                END IF;
        END;

        RAISE NOTICE 'PASS: %', v_case.label;

    END LOOP;

END;
$$;

RESET ROLE;


-- Check that the identical retry did not insert a third row.

DO $$
DECLARE
    f jsonb :=
        current_setting('assessment_test.fixture')::jsonb;
BEGIN

    IF (
        SELECT count(*)
        FROM public.talent_application_assessments
        WHERE application_id =
            (f->>'application_id')::uuid
    ) <> 2 THEN
        RAISE EXCEPTION 'Duplicate persistence detected.';
    END IF;

    RAISE NOTICE 'PASS 22: Exactly two generations persisted';

END;
$$;


-- Verify permissions.

DO $$
DECLARE
    v_signature text :=
        'public.save_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean)';

    v_role text;
BEGIN

    IF NOT has_function_privilege(
        'service_role', v_signature, 'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Backend RPC permission missing.';
    END IF;

    FOREACH v_role IN ARRAY
        ARRAY['anon', 'authenticated']
    LOOP

        IF has_function_privilege(
            v_role, v_signature, 'EXECUTE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected save permission for %', v_role;
        END IF;

    END LOOP;

    RAISE NOTICE 'PASS 23: Save RPC permissions';

END;
$$;


SET LOCAL ROLE authenticated;

DO $$
BEGIN
    BEGIN

        PERFORM public.save_application_assessment(
            NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, NULL
        );

        RAISE EXCEPTION 'Authenticated direct save accepted.';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS 24: Authenticated direct save denied';
    END;
END;
$$;

RESET ROLE;


SET LOCAL ROLE anon;

DO $$
BEGIN
    BEGIN

        PERFORM public.save_application_assessment(
            NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, NULL
        );

        RAISE EXCEPTION 'Anonymous direct save accepted.';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS 25: Anonymous direct save denied';
    END;
END;
$$;

RESET ROLE;
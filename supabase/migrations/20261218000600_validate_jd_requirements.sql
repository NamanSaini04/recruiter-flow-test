CREATE FUNCTION public.valid_jd_requirements(payload jsonb)
RETURNS boolean
LANGUAGE plpgsql
IMMUTABLE
SET search_path = ''
AS $$
DECLARE
    required_keys constant text[] := ARRAY[
        'must_have',
        'nice_to_have',
        'years_of_experience',
        'industries',
        'certifications',
        'languages'
    ];

    field_name text;
    entry jsonb;

BEGIN
    IF jsonb_typeof(payload) IS DISTINCT FROM 'object' THEN
        RETURN false;
    END IF;

    IF NOT (payload ?& required_keys)
       OR (payload - required_keys) <> '{}'::jsonb THEN
        RETURN false;
    END IF;

    FOREACH field_name IN ARRAY required_keys LOOP

        IF jsonb_typeof(payload -> field_name)
            IS DISTINCT FROM 'array' THEN
            RETURN false;
        END IF;

        IF jsonb_array_length(payload -> field_name) > 30 THEN
            RETURN false;
        END IF;

        FOR entry IN
            SELECT jsonb_array_elements(payload -> field_name)
        LOOP
            IF jsonb_typeof(entry) IS DISTINCT FROM 'string'
                OR char_length(entry #>> '{}') > 300
                OR (entry #>> '{}') !~ '[^[:space:]]' THEN
                RETURN false;
            END IF;
        END LOOP;

    END LOOP;

    RETURN true;
END;
$$;

ALTER TABLE public.talent_roles
ADD CONSTRAINT talent_roles_valid_jd_requirements
CHECK (
    jd_requirements IS NULL
    OR public.valid_jd_requirements(jd_requirements)
);
CREATE FUNCTION public.valid_competency_framework(
    framework jsonb
)
RETURNS boolean
LANGUAGE plpgsql
IMMUTABLE
STRICT
SET search_path = pg_catalog
AS $$
DECLARE
    items jsonb;
    item jsonb;
    name_text text;
    description_text text;
    name_key text;
    weight_text text;
    seen_names text[] := ARRAY[]::text[];
    total_weight integer := 0;
BEGIN
    IF jsonb_typeof(framework) IS DISTINCT FROM 'object' THEN
        RETURN false;
    END IF;

    IF NOT (framework ? 'competencies')
       OR framework - 'competencies' <> '{}'::jsonb THEN
        RETURN false;
    END IF;

    items := framework -> 'competencies';

    IF jsonb_typeof(items) IS DISTINCT FROM 'array' THEN
        RETURN false;
    END IF;

    IF jsonb_array_length(items) NOT BETWEEN 1 AND 10 THEN
        RETURN false;
    END IF;

    FOR item IN
        SELECT value FROM jsonb_array_elements(items)
    LOOP
        IF jsonb_typeof(item) IS DISTINCT FROM 'object' THEN
            RETURN false;
        END IF;

        IF NOT (
            item ?& ARRAY['name', 'description', 'weight']
        ) OR (
            item - ARRAY['name', 'description', 'weight']
        ) <> '{}'::jsonb THEN
            RETURN false;
        END IF;

        IF jsonb_typeof(item -> 'name') <> 'string'
           OR jsonb_typeof(item -> 'description') <> 'string'
           OR jsonb_typeof(item -> 'weight') <> 'number' THEN
            RETURN false;
        END IF;

        name_text := item ->> 'name';
        description_text := item ->> 'description';
        weight_text := item ->> 'weight';

        name_key := lower(
            btrim(
                regexp_replace(
                    name_text, '[[:space:]]+', ' ', 'g'
                )
            )
        );

        IF name_key = ''
           OR char_length(name_text) > 120 THEN
            RETURN false;
        END IF;

        IF btrim(
            regexp_replace(
                description_text, '[[:space:]]+', ' ', 'g'
            )
        ) = ''
           OR char_length(description_text) > 500 THEN
            RETURN false;
        END IF;

        IF name_key = ANY(seen_names) THEN
            RETURN false;
        END IF;

        seen_names := array_append(seen_names, name_key);

        IF weight_text !~ '^[1-9][0-9]{0,2}$' THEN
            RETURN false;
        END IF;

        IF weight_text::integer NOT BETWEEN 1 AND 100 THEN
            RETURN false;
        END IF;

        total_weight := total_weight + weight_text::integer;

    END LOOP;

    RETURN total_weight = 100;
END;
$$;


ALTER TABLE public.talent_roles
ADD COLUMN competency_framework jsonb;


ALTER TABLE public.talent_roles
ADD CONSTRAINT talent_roles_competency_framework_check
CHECK (
    competency_framework IS NULL
    OR public.valid_competency_framework(
        competency_framework
    )
);


GRANT UPDATE (competency_framework)
ON public.talent_roles
TO authenticated;
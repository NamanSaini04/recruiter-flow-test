-- Synthetic fixture only; never use on a real database.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'candidate_review_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
ALTER TABLE public.talent_roles ADD COLUMN competency_revision integer NOT NULL DEFAULT 0;
ALTER TABLE public.talent_roles ADD COLUMN competency_framework jsonb NOT NULL DEFAULT '{"competencies":[{"name":"Python","weight":60},{"name":"SQL","weight":40}]}';
ALTER TABLE public.talent_roles ADD COLUMN competency_approved_at timestamptz DEFAULT now();
ALTER TABLE public.talent_roles ADD COLUMN competency_approved_by uuid;
UPDATE public.talent_roles SET competency_approved_by=owner_id;
CREATE FUNCTION public.valid_competency_framework(value jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT jsonb_typeof(value->'competencies')='array' AND jsonb_array_length(value->'competencies')=2
$$;

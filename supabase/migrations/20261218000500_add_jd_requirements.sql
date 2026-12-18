ALTER TABLE public.talent_roles
ADD COLUMN jd_requirements JSONB;

ALTER TABLE public.talent_roles
ADD CONSTRAINT talent_roles_jd_requirements_object
CHECK (
    jd_requirements IS NULL
    OR jsonb_typeof(jd_requirements) = 'object'
);

GRANT UPDATE (jd_requirements)
ON TABLE public.talent_roles
TO authenticated;
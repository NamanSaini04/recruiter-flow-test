GRANT UPDATE (
    title,
    location,
    job_description,
    hiring_manager_notes,
    department,
    hiring_manager_name,
    hiring_manager_email,
    seniority_tier,
    salary_min,
    salary_max,
    salary_currency,
    salary_period,
    employment_type,
    notice_period_days,
    target_start_date,
    number_of_openings
)
ON public.talent_roles
TO authenticated;

CREATE POLICY role_update
ON public.talent_roles
FOR UPDATE
TO authenticated
USING (
    owner_id = (SELECT auth.uid())
    AND status = 'Draft'
)
WITH CHECK (
    owner_id = (SELECT auth.uid())
    AND status = 'Draft'
);
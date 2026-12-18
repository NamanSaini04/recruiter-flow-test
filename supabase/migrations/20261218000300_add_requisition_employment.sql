ALTER TABLE public.talent_roles
ADD COLUMN employment_type TEXT
    CHECK (employment_type IN (
        'Full-time',
        'Part-time',
        'Contract',
        'Temporary',
        'Internship'
    )),
ADD COLUMN notice_period_days INTEGER
    CHECK (notice_period_days >= 0),
ADD COLUMN target_start_date DATE,
ADD COLUMN number_of_openings INTEGER
    CHECK (number_of_openings >= 1);
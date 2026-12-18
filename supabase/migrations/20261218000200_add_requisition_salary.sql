ALTER TABLE public.talent_roles
ADD COLUMN seniority_tier TEXT
    CHECK (seniority_tier IN ('Entry', 'Mid-Senior', 'Executive')),
ADD COLUMN salary_min INTEGER CHECK (salary_min >= 0),
ADD COLUMN salary_max INTEGER CHECK (salary_max >= 0),
ADD COLUMN salary_currency TEXT,
ADD COLUMN salary_period TEXT
    CHECK (salary_period IN ('monthly', 'annual')),
ADD CONSTRAINT valid_salary_range
    CHECK (salary_max >= salary_min);
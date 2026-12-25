-- Requests do not grant access. Only the database operator can review this table.
CREATE TABLE talent_private.recruiter_access_requests (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 full_name text NOT NULL CHECK (length(full_name) BETWEEN 1 AND 160),
 email text NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 320 AND email=lower(email)),
 company text NOT NULL CHECK (length(company) BETWEEN 1 AND 160),
 organisation_type text NOT NULL CHECK (length(organisation_type) BETWEEN 1 AND 160),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX recruiter_access_requests_created_at ON talent_private.recruiter_access_requests (created_at);
REVOKE ALL ON talent_private.recruiter_access_requests FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON SEQUENCE talent_private.recruiter_access_requests_id_seq FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.submit_recruiter_access_request(p_name text, p_email text, p_company text, p_organisation_type text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_name IS NULL OR p_email IS NULL OR p_company IS NULL OR p_organisation_type IS NULL
 OR length(p_name) NOT BETWEEN 1 AND 160 OR length(p_email) NOT BETWEEN 3 AND 320
 OR length(p_company) NOT BETWEEN 1 AND 160 OR length(p_organisation_type) NOT BETWEEN 1 AND 160
 OR p_name <> btrim(p_name) OR p_email <> lower(btrim(p_email)) OR p_company <> btrim(p_company)
 OR p_organisation_type <> btrim(p_organisation_type)
 OR p_email !~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'
 OR talent_private.hunt_has_forbidden_controls(p_name || p_email || p_company || p_organisation_type) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid request.';
 END IF;
 -- Serialize quota checks, duplicate detection and insertion across workers.
 PERFORM pg_advisory_xact_lock(1179344723, 1381053009);
 IF EXISTS(SELECT 1 FROM talent_private.recruiter_access_requests WHERE email=p_email) THEN RETURN true; END IF;
 IF (SELECT count(*) FROM talent_private.recruiter_access_requests WHERE created_at > clock_timestamp() - interval '1 hour') >= 100 THEN
  RAISE SQLSTATE 'PT429' USING MESSAGE='Request capacity temporarily unavailable.';
 END IF;
 INSERT INTO talent_private.recruiter_access_requests(full_name,email,company,organisation_type)
 VALUES(p_name,p_email,p_company,p_organisation_type);
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.submit_recruiter_access_request(text,text,text,text) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.submit_recruiter_access_request(text,text,text,text) TO service_role;

-- Isolated development only. Apply in one transaction; never enable remotely.
-- Existing owner scheduling, AI scores, stages and released snapshots remain unchanged.
CREATE TABLE talent_private.m9_interviewer_dev_gate(singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),enabled boolean NOT NULL DEFAULT false);
INSERT INTO talent_private.m9_interviewer_dev_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_interviewer_dev_gate FROM PUBLIC,anon,authenticated,service_role;
-- No backfill: pre-existing interviews lack proof of source incarnation. New
-- interviews capture an FK even while the interviewer feature is disabled.
CREATE TABLE talent_private.m9_interview_sources(
 interview_id uuid PRIMARY KEY REFERENCES talent_private.interviews(id) ON DELETE RESTRICT,
 candidate_kind text NOT NULL CHECK(candidate_kind IN ('apply','hunt')),candidate_id uuid NOT NULL,cancelled_at timestamptz,
 apply_ref uuid REFERENCES public.talent_applications(id) ON DELETE SET NULL,
 hunt_ref uuid REFERENCES public.talent_hunt_candidates(id) ON DELETE SET NULL,
 CHECK((candidate_kind='apply' AND hunt_ref IS NULL AND (apply_ref IS NULL OR apply_ref=candidate_id))
    OR (candidate_kind='hunt' AND apply_ref IS NULL AND (hunt_ref IS NULL OR hunt_ref=candidate_id)))
);
REVOKE ALL ON talent_private.m9_interview_sources FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_i_capture_source() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 INSERT INTO talent_private.m9_interview_sources(interview_id,candidate_kind,candidate_id,apply_ref,hunt_ref,cancelled_at)
 VALUES(NEW.id,NEW.candidate_kind,NEW.candidate_id,CASE WHEN NEW.candidate_kind='apply' THEN NEW.candidate_id ELSE NULL END,
  CASE WHEN NEW.candidate_kind='hunt' THEN NEW.candidate_id ELSE NULL END,CASE WHEN NEW.status='cancelled' THEN clock_timestamp() ELSE NULL END);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_capture_source() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_i_capture_source AFTER INSERT ON talent_private.interviews FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_capture_source();
CREATE TABLE talent_private.m9_interview_assignments(
 id uuid PRIMARY KEY,client_id uuid NOT NULL,job_id uuid NOT NULL,
 job_ref uuid REFERENCES public.talent_roles(id) ON DELETE SET NULL,
 owner_id uuid NOT NULL,owner_ref uuid REFERENCES auth.users(id) ON DELETE SET NULL,
 owner_grant_id uuid NOT NULL,owner_grant_ref uuid REFERENCES talent_private.m9_grants(id) ON DELETE SET NULL,
 interview_id uuid NOT NULL REFERENCES talent_private.interviews(id) ON DELETE RESTRICT,
 grant_id uuid NOT NULL,grant_ref uuid REFERENCES talent_private.m9_grants(id) ON DELETE SET NULL,
 interviewer_id uuid NOT NULL,subject_ref uuid REFERENCES auth.users(id) ON DELETE SET NULL,
 candidate_kind text NOT NULL CHECK(candidate_kind IN ('apply','hunt')),
 candidate_id uuid NOT NULL,
 apply_ref uuid REFERENCES public.talent_applications(id) ON DELETE SET NULL,
 hunt_ref uuid REFERENCES public.talent_hunt_candidates(id) ON DELETE SET NULL,
 state text NOT NULL DEFAULT 'active' CHECK(state IN ('active','revoked')),
 revision integer NOT NULL DEFAULT 1 CHECK(revision IN (1,2)),
 score_revision integer NOT NULL DEFAULT 0 CHECK(score_revision BETWEEN 0 AND 2147483647),
 created_by uuid NOT NULL,create_request_id uuid NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 revoked_by uuid,revoke_request_id uuid,revoked_at timestamptz,
 CHECK(job_ref IS NULL OR job_ref=job_id),CHECK(owner_ref IS NULL OR owner_ref=owner_id),
 CHECK(subject_ref IS NULL OR subject_ref=interviewer_id),CHECK(grant_ref IS NULL OR grant_ref=grant_id),
 CHECK(owner_grant_ref IS NULL OR owner_grant_ref=owner_grant_id),
 CHECK((candidate_kind='apply' AND hunt_ref IS NULL AND (apply_ref IS NULL OR apply_ref=candidate_id))
    OR (candidate_kind='hunt' AND apply_ref IS NULL AND (hunt_ref IS NULL OR hunt_ref=candidate_id))),
 CHECK((state='active' AND revision=1 AND revoked_by IS NULL AND revoke_request_id IS NULL AND revoked_at IS NULL)
    OR (state='revoked' AND revision=2 AND revoked_by IS NOT NULL AND revoke_request_id IS NOT NULL AND revoked_at IS NOT NULL)),
 UNIQUE(created_by,create_request_id)
);
CREATE UNIQUE INDEX m9_interview_assignment_active ON talent_private.m9_interview_assignments(interview_id,interviewer_id)
 WHERE state='active' AND job_ref IS NOT NULL AND owner_ref IS NOT NULL AND owner_grant_ref IS NOT NULL AND subject_ref IS NOT NULL AND grant_ref IS NOT NULL
  AND ((candidate_kind='apply' AND apply_ref IS NOT NULL) OR (candidate_kind='hunt' AND hunt_ref IS NOT NULL));
CREATE UNIQUE INDEX m9_interview_assignment_revoke_request ON talent_private.m9_interview_assignments(revoked_by,revoke_request_id) WHERE revoked_by IS NOT NULL;
CREATE INDEX m9_interview_assignment_subject ON talent_private.m9_interview_assignments(interviewer_id,candidate_kind,job_id,id);
CREATE INDEX m9_interview_assignment_owner ON talent_private.m9_interview_assignments(client_id,job_id,interview_id,id);
CREATE TABLE talent_private.m9_interviewer_scores(
 assignment_id uuid NOT NULL REFERENCES talent_private.m9_interview_assignments(id) ON DELETE RESTRICT,
 revision integer NOT NULL CHECK(revision BETWEEN 1 AND 2147483647),request_id uuid NOT NULL UNIQUE,
 actor_id uuid NOT NULL,evaluations jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(assignment_id,revision)
);
CREATE TABLE talent_private.m9_interviewer_events(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,assignment_id uuid NOT NULL,client_id uuid NOT NULL,
 job_id uuid NOT NULL,interview_id uuid NOT NULL,interviewer_id uuid NOT NULL,
 action text NOT NULL CHECK(action IN ('assigned','revoked','scope_detached','score_submitted')),
 actor_id uuid,revision integer NOT NULL CHECK(revision>=1),created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((action='scope_detached' AND actor_id IS NULL) OR (action<>'scope_detached' AND actor_id IS NOT NULL))
);
CREATE INDEX m9_interviewer_events_scope ON talent_private.m9_interviewer_events(client_id,job_id,interview_id,id DESC);
REVOKE ALL ON talent_private.m9_interview_assignments,talent_private.m9_interviewer_scores,talent_private.m9_interviewer_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.m9_interviewer_events_id_seq FROM PUBLIC,anon,authenticated,service_role;
-- Detached role, user or job incarnations cannot revive old assignments.
CREATE FUNCTION talent_private.m9_i_audit_detach() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 -- Record each update that actually detaches at least one binding, including
 -- later detachments on revoked assignments. Events do not identify which
 -- binding changed; one lifecycle action can therefore emit multiple events.
 IF (OLD.job_ref IS NOT NULL AND NEW.job_ref IS NULL) OR (OLD.owner_ref IS NOT NULL AND NEW.owner_ref IS NULL)
    OR (OLD.owner_grant_ref IS NOT NULL AND NEW.owner_grant_ref IS NULL) OR (OLD.grant_ref IS NOT NULL AND NEW.grant_ref IS NULL)
    OR (OLD.subject_ref IS NOT NULL AND NEW.subject_ref IS NULL) OR (OLD.apply_ref IS NOT NULL AND NEW.apply_ref IS NULL)
    OR (OLD.hunt_ref IS NOT NULL AND NEW.hunt_ref IS NULL) THEN
  INSERT INTO talent_private.m9_interviewer_events(assignment_id,client_id,job_id,interview_id,interviewer_id,action,revision)
  VALUES(OLD.id,OLD.client_id,OLD.job_id,OLD.interview_id,OLD.interviewer_id,'scope_detached',OLD.revision);
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_audit_detach() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_i_audit_detach BEFORE UPDATE OF job_ref,owner_ref,owner_grant_ref,grant_ref,subject_ref,apply_ref,hunt_ref ON talent_private.m9_interview_assignments FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_audit_detach();
CREATE FUNCTION talent_private.m9_i_detach_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.state<>'active' OR NEW.job_ref IS NULL OR NEW.subject_ref IS NULL OR NEW.role_name IS DISTINCT FROM OLD.role_name
  OR NEW.client_id IS DISTINCT FROM OLD.client_id OR NEW.job_id IS DISTINCT FROM OLD.job_id
  OR NEW.subject_id IS DISTINCT FROM OLD.subject_id OR NEW.release_version IS DISTINCT FROM OLD.release_version THEN
  UPDATE talent_private.m9_interview_assignments SET grant_ref=CASE WHEN grant_ref=OLD.id THEN NULL ELSE grant_ref END,
   owner_grant_ref=CASE WHEN owner_grant_ref=OLD.id THEN NULL ELSE owner_grant_ref END
   WHERE grant_ref=OLD.id OR owner_grant_ref=OLD.id; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_detach_grant() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_i_detach_grant AFTER UPDATE OF state,job_ref,subject_ref,role_name,client_id,job_id,subject_id,release_version ON talent_private.m9_grants FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_detach_grant();
CREATE FUNCTION talent_private.m9_i_detach_job() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.client_id IS DISTINCT FROM OLD.client_id OR NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
  UPDATE talent_private.m9_interview_assignments SET job_ref=NULL WHERE job_ref=OLD.id; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_detach_job() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_i_detach_job AFTER UPDATE OF client_id,owner_id ON public.talent_roles FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_detach_job();
-- A privileged source move invalidates both the interview provenance and all
-- existing assignments permanently, even if the candidate is moved back.
CREATE FUNCTION talent_private.m9_i_source_move() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.job_id IS DISTINCT FROM OLD.job_id THEN
  IF TG_TABLE_NAME='talent_applications' THEN
   UPDATE talent_private.m9_interview_sources SET apply_ref=NULL WHERE apply_ref=OLD.id;
   UPDATE talent_private.m9_interview_assignments SET apply_ref=NULL WHERE apply_ref=OLD.id;
  ELSE
   UPDATE talent_private.m9_interview_sources SET hunt_ref=NULL WHERE hunt_ref=OLD.id;
   UPDATE talent_private.m9_interview_assignments SET hunt_ref=NULL WHERE hunt_ref=OLD.id;
  END IF;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_source_move() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_i_source_move AFTER UPDATE OF job_id ON public.talent_applications FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_source_move();
CREATE TRIGGER m9_i_source_move AFTER UPDATE OF job_id ON public.talent_hunt_candidates FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_source_move();
-- A privileged interview scope change invalidates provenance and assignments,
-- including when the scope is later changed back. Schedule edits are unaffected.
CREATE FUNCTION talent_private.m9_i_interview_scope_move() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.client_id IS DISTINCT FROM OLD.client_id OR NEW.job_id IS DISTINCT FROM OLD.job_id
  OR NEW.owner_id IS DISTINCT FROM OLD.owner_id OR NEW.candidate_kind IS DISTINCT FROM OLD.candidate_kind
  OR NEW.candidate_id IS DISTINCT FROM OLD.candidate_id THEN
  UPDATE talent_private.m9_interview_sources SET apply_ref=NULL,hunt_ref=NULL WHERE interview_id=OLD.id;
  UPDATE talent_private.m9_interview_assignments SET job_ref=NULL WHERE interview_id=OLD.id;
 END IF;
 IF NEW.status='cancelled' AND OLD.status IS DISTINCT FROM 'cancelled' THEN
  UPDATE talent_private.m9_interview_sources SET cancelled_at=coalesce(cancelled_at,clock_timestamp()) WHERE interview_id=OLD.id;
  UPDATE talent_private.m9_interview_assignments SET grant_ref=NULL WHERE interview_id=OLD.id AND state='active';
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_interview_scope_move() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_i_interview_scope_move AFTER UPDATE OF client_id,job_id,owner_id,candidate_kind,candidate_id,status ON talent_private.interviews
 FOR EACH ROW EXECUTE FUNCTION talent_private.m9_i_interview_scope_move();
-- Offboarding remains possible with the interview/HUNT content gates closed.
CREATE FUNCTION talent_private.m9_i_gate(p_kind text,p_content boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE enabled boolean;
BEGIN
 SELECT g.enabled INTO enabled FROM talent_private.m9_interviewer_dev_gate g WHERE singleton FOR SHARE;
 IF enabled IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Interviewer workspace unavailable.'; END IF;
 IF p_content THEN
  IF p_kind IS NULL OR p_kind NOT IN ('apply','hunt') THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid candidate source.'; END IF;
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  PERFORM talent_private.require_interview_dev();
  PERFORM talent_private.require_interview_hunt(p_kind);
 END IF;
 PERFORM talent_private.m9_lock_gate();
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_gate(text,boolean) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_i_assignment_json(p_id uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('id',a.id,'client_id',a.client_id,'job_id',a.job_id,'interview_id',a.interview_id,
  'grant_id',a.grant_id,'interviewer_id',a.interviewer_id,'candidate_kind',a.candidate_kind,
  'state',CASE WHEN a.state='revoked' THEN 'revoked' WHEN a.job_ref IS NULL OR a.owner_ref IS NULL OR a.owner_grant_ref IS NULL
     OR a.grant_ref IS NULL OR a.subject_ref IS NULL OR (a.candidate_kind='apply' AND a.apply_ref IS NULL)
     OR (a.candidate_kind='hunt' AND a.hunt_ref IS NULL) THEN 'scope_unavailable' ELSE 'active' END,
  'revision',a.revision,'created_by',a.created_by,'created_at',a.created_at,'revoked_by',a.revoked_by,'revoked_at',a.revoked_at)
 FROM talent_private.m9_interview_assignments a WHERE a.id=p_id
$$;
REVOKE ALL ON FUNCTION talent_private.m9_i_assignment_json(uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_i_score_json(p_id uuid,p_revision integer) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('assignment_id',a.id,'interview_id',a.interview_id,'client_id',a.client_id,'job_id',a.job_id,
  'candidate_kind',a.candidate_kind,'interviewer_id',a.interviewer_id,'revision',s.revision,'request_id',s.request_id,
  'actor_id',s.actor_id,'created_at',s.created_at,'evaluations',s.evaluations)
 FROM talent_private.m9_interview_assignments a JOIN talent_private.m9_interviewer_scores s ON s.assignment_id=a.id
 WHERE a.id=p_id AND s.revision=p_revision
$$;
REVOKE ALL ON FUNCTION talent_private.m9_i_score_json(uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_i_evaluations(p_framework jsonb,p_evaluations jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE item jsonb; n integer;
BEGIN
 IF jsonb_typeof(p_framework) IS DISTINCT FROM 'object' OR jsonb_typeof(p_framework->'competencies') IS DISTINCT FROM 'array'
  OR jsonb_typeof(p_evaluations) IS DISTINCT FROM 'array' OR jsonb_array_length(p_evaluations) NOT BETWEEN 1 AND 10
  OR octet_length(p_evaluations::text)>50000 THEN RETURN false; END IF;
 SELECT count(DISTINCT x->>'competency_name') INTO n FROM jsonb_array_elements(p_evaluations) x;
 IF n<>jsonb_array_length(p_evaluations) THEN RETURN false; END IF;
 FOR item IN SELECT value FROM jsonb_array_elements(p_evaluations) LOOP
  IF jsonb_typeof(item) IS DISTINCT FROM 'object' OR item-'competency_name'-'rating'-'evidence'-'note'<>'{}'::jsonb
   OR NOT (item ?& ARRAY['competency_name','rating','evidence','note'])
   OR jsonb_typeof(item->'competency_name') IS DISTINCT FROM 'string'
   OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(p_framework->'competencies') c WHERE c->>'name'=item->>'competency_name')
   OR jsonb_typeof(item->'rating') IS DISTINCT FROM 'number' OR item->>'rating' !~ '^[1-5]$'
   OR jsonb_typeof(item->'evidence') IS DISTINCT FROM 'string'
   OR NOT talent_private.valid_interview_text(item->>'evidence',2000,true)
   OR jsonb_typeof(item->'note') IS DISTINCT FROM 'string'
   OR NOT talent_private.valid_interview_text(item->>'note',2000,false) THEN RETURN false; END IF;
 END LOOP;
 RETURN true;
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_evaluations(jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_i_source(item talent_private.interviews) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM 1 FROM talent_private.m9_interview_sources s WHERE s.interview_id=item.id
  AND s.candidate_kind=item.candidate_kind AND s.candidate_id=item.candidate_id
  AND ((s.candidate_kind='apply' AND s.apply_ref=s.candidate_id) OR (s.candidate_kind='hunt' AND s.hunt_ref=s.candidate_id)) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview source unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_source(talent_private.interviews) FROM PUBLIC,anon,authenticated,service_role;
-- These checks retain the existing owner boundary; grants do not delegate it.
CREATE FUNCTION talent_private.m9_i_owner(p_client uuid,p_job uuid,p_interview uuid,p_kind text,p_content boolean)
RETURNS talent_private.interviews LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; item talent_private.interviews%ROWTYPE;
BEGIN
 PERFORM talent_private.m9_i_gate(p_kind,p_content);
 IF p_client IS NULL OR p_job IS NULL OR p_interview IS NULL OR (p_kind IS NOT NULL AND p_kind NOT IN ('apply','hunt')) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview scope.'; END IF;
 IF public.m9_access_check(p_client,p_job,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 actor:=auth.uid();
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job AND r.client_id=p_client AND r.owner_id=actor
  AND (NOT p_content OR r.status='Active') FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 SELECT * INTO item FROM talent_private.interviews i WHERE i.id=p_interview AND i.client_id=p_client
  AND i.job_id=p_job AND i.owner_id=actor AND (p_kind IS NULL OR i.candidate_kind=p_kind) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 IF p_content THEN
  PERFORM talent_private.interview_source(p_job,item.candidate_kind,item.candidate_id);
  PERFORM talent_private.m9_i_source(item);
 END IF;
 RETURN item;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_owner(uuid,uuid,uuid,text,boolean) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_interview_assign(p_id uuid,p_request_id uuid,p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_grant_id uuid,p_candidate_kind text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; subject uuid; owner_grant uuid; item talent_private.interviews%ROWTYPE; prior talent_private.m9_interview_assignments%ROWTYPE;
BEGIN
 IF p_id IS NULL OR p_request_id IS NULL OR p_grant_id IS NULL OR p_id='00000000-0000-0000-0000-000000000000'::uuid
  OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid OR p_grant_id='00000000-0000-0000-0000-000000000000'::uuid THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assignment.'; END IF;
 item:=talent_private.m9_i_owner(p_client_id,p_job_id,p_interview_id,p_candidate_kind,true); actor:=auth.uid();
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734131));
 SELECT * INTO prior FROM talent_private.m9_interview_assignments a
  WHERE a.id=p_id OR (a.created_by=actor AND a.create_request_id=p_request_id) FOR UPDATE;
 IF FOUND THEN
  IF prior.id<>p_id OR prior.created_by<>actor OR prior.create_request_id<>p_request_id OR prior.client_id<>p_client_id
   OR prior.job_id<>p_job_id OR prior.interview_id<>p_interview_id OR prior.grant_id<>p_grant_id OR prior.candidate_kind<>p_candidate_kind THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment request conflict.'; END IF;
  RETURN talent_private.m9_i_assignment_json(prior.id);
 END IF;
 IF item.status='cancelled' THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview unavailable.'; END IF;
 PERFORM 1 FROM talent_private.m9_interview_sources WHERE interview_id=item.id AND cancelled_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview unavailable.'; END IF;
 SELECT g.id INTO owner_grant FROM talent_private.m9_grants g WHERE g.subject_id=actor AND g.subject_ref=actor
  AND g.client_id=p_client_id AND g.job_id=p_job_id AND g.job_ref=p_job_id AND g.role_name='recruiter' AND g.state='active' FOR SHARE;
 IF owner_grant IS NULL THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 SELECT g.subject_id INTO subject FROM talent_private.m9_grants g WHERE g.id=p_grant_id;
 IF subject IS NULL OR talent_private.m9_lock_account(subject) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Interviewer unavailable.'; END IF;
 PERFORM 1 FROM talent_private.m9_grants g WHERE g.id=p_grant_id AND g.subject_id=subject AND g.subject_ref=subject
  AND g.client_id=p_client_id AND g.job_id=p_job_id AND g.job_ref=p_job_id AND g.role_name='interviewer'
  AND g.release_version IS NULL AND g.state='active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interviewer unavailable.'; END IF;
 INSERT INTO talent_private.m9_interview_assignments(id,client_id,job_id,job_ref,owner_id,owner_ref,owner_grant_id,owner_grant_ref,interview_id,grant_id,grant_ref,
  interviewer_id,subject_ref,candidate_kind,candidate_id,apply_ref,hunt_ref,created_by,create_request_id)
 VALUES(p_id,p_client_id,p_job_id,p_job_id,actor,actor,owner_grant,owner_grant,p_interview_id,p_grant_id,p_grant_id,subject,subject,p_candidate_kind,item.candidate_id,
  CASE WHEN p_candidate_kind='apply' THEN item.candidate_id ELSE NULL END,
  CASE WHEN p_candidate_kind='hunt' THEN item.candidate_id ELSE NULL END,actor,p_request_id);
 INSERT INTO talent_private.m9_interviewer_events(assignment_id,client_id,job_id,interview_id,interviewer_id,action,actor_id,revision)
 VALUES(p_id,p_client_id,p_job_id,p_interview_id,subject,'assigned',actor,1);
 RETURN talent_private.m9_i_assignment_json(p_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.m9_interview_assign(uuid,uuid,uuid,uuid,uuid,uuid,text) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_interview_revoke(p_id uuid,p_client_id uuid,p_job_id uuid,p_expected_revision integer,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.m9_interview_assignments%ROWTYPE; item talent_private.interviews%ROWTYPE;
BEGIN
 IF p_id IS NULL OR p_client_id IS NULL OR p_job_id IS NULL OR p_expected_revision IS DISTINCT FROM 1 OR p_request_id IS NULL
  OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revocation.'; END IF;
 PERFORM talent_private.m9_i_gate(NULL,false);
 IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 actor:=auth.uid();
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 SELECT * INTO a FROM talent_private.m9_interview_assignments WHERE id=p_id AND client_id=p_client_id AND job_id=p_job_id;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 item:=talent_private.m9_i_owner(p_client_id,p_job_id,a.interview_id,NULL,false); actor:=auth.uid();
 SELECT * INTO a FROM talent_private.m9_interview_assignments WHERE id=p_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 IF a.state='revoked' THEN
  IF a.revoked_by=actor AND a.revoke_request_id=p_request_id THEN RETURN talent_private.m9_i_assignment_json(a.id); END IF;
  RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment changed.';
 END IF;
 UPDATE talent_private.m9_interview_assignments SET state='revoked',revision=2,revoked_by=actor,
  revoke_request_id=p_request_id,revoked_at=clock_timestamp() WHERE id=p_id;
 INSERT INTO talent_private.m9_interviewer_events(assignment_id,client_id,job_id,interview_id,interviewer_id,action,actor_id,revision)
 VALUES(a.id,a.client_id,a.job_id,a.interview_id,a.interviewer_id,'revoked',actor,2);
 RETURN talent_private.m9_i_assignment_json(p_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Revocation request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.m9_interview_revoke(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_i_assigned(p_id uuid,p_kind text,p_write boolean)
RETURNS talent_private.m9_interview_assignments LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.m9_interview_assignments%ROWTYPE; item talent_private.interviews%ROWTYPE;
BEGIN
 PERFORM talent_private.m9_i_gate(p_kind,true);
 IF p_id IS NULL OR p_id='00000000-0000-0000-0000-000000000000'::uuid THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assignment.'; END IF;
 actor:=talent_private.m9_lock_actor();
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734111));
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN PERFORM talent_private.m9_lock_admin(); END IF;
 SELECT * INTO a FROM talent_private.m9_interview_assignments WHERE id=p_id AND interviewer_id=actor AND candidate_kind=p_kind;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 IF public.m9_access_check(a.client_id,a.job_id,'interviewer',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 IF talent_private.m9_lock_account(a.owner_id) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 PERFORM 1 FROM talent_private.m9_grants g WHERE g.id=a.grant_id AND g.subject_id=actor AND g.subject_ref=actor
  AND g.client_id=a.client_id AND g.job_id=a.job_id AND g.job_ref=a.job_id AND g.role_name='interviewer' AND g.state='active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 PERFORM 1 FROM talent_private.m9_grants g WHERE g.id=a.owner_grant_id AND g.subject_id=a.owner_id AND g.subject_ref=a.owner_id
  AND g.client_id=a.client_id AND g.job_id=a.job_id AND g.job_ref=a.job_id AND g.role_name='recruiter' AND g.state='active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 SELECT * INTO item FROM talent_private.interviews i WHERE i.id=a.interview_id AND i.client_id=a.client_id
  AND i.job_id=a.job_id AND i.owner_id=a.owner_id AND i.candidate_kind=p_kind AND i.status<>'cancelled' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 PERFORM talent_private.interview_source(a.job_id,item.candidate_kind,item.candidate_id);
 PERFORM talent_private.m9_i_source(item);
 PERFORM 1 FROM talent_private.m9_interview_sources WHERE interview_id=item.id AND cancelled_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 IF p_write THEN
  SELECT * INTO a FROM talent_private.m9_interview_assignments x WHERE x.id=p_id AND x.interviewer_id=actor
   AND x.state='active' AND x.job_ref=x.job_id AND x.owner_ref=x.owner_id AND x.owner_grant_ref=x.owner_grant_id AND x.subject_ref=actor AND x.grant_ref=x.grant_id
   AND x.candidate_id=item.candidate_id AND ((x.candidate_kind='apply' AND x.apply_ref=x.candidate_id) OR (x.candidate_kind='hunt' AND x.hunt_ref=x.candidate_id)) FOR UPDATE;
 ELSE
  SELECT * INTO a FROM talent_private.m9_interview_assignments x WHERE x.id=p_id AND x.interviewer_id=actor
   AND x.state='active' AND x.job_ref=x.job_id AND x.owner_ref=x.owner_id AND x.owner_grant_ref=x.owner_grant_id AND x.subject_ref=actor AND x.grant_ref=x.grant_id
   AND x.candidate_id=item.candidate_id AND ((x.candidate_kind='apply' AND x.apply_ref=x.candidate_id) OR (x.candidate_kind='hunt' AND x.hunt_ref=x.candidate_id)) FOR SHARE;
 END IF;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 RETURN a;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_i_assigned(uuid,text,boolean) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_interviewer_get(p_id uuid,p_candidate_kind text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.m9_interview_assignments%ROWTYPE; item talent_private.interviews%ROWTYPE;
BEGIN
 a:=talent_private.m9_i_assigned(p_id,p_candidate_kind,false);
 SELECT * INTO item FROM talent_private.interviews WHERE id=a.interview_id;
 RETURN jsonb_build_object('assignment',talent_private.m9_i_assignment_json(a.id),
  'interview',jsonb_build_object('id',item.id,'candidate_kind',item.candidate_kind,'candidate_id',item.candidate_id,
   'status',item.status,'scheduled_at',item.scheduled_at,'duration_minutes',item.duration_minutes,
   'questions',item.questions,'framework_revision',item.framework_revision,'framework',item.framework,
   'framework_approved_at',item.framework_approved_at,'framework_approved_by',item.framework_approved_by),
  'scorecard',talent_private.m9_i_score_json(a.id,a.score_revision));
END $$;
REVOKE ALL ON FUNCTION public.m9_interviewer_get(uuid,text) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_interviewer_submit(p_id uuid,p_request_id uuid,p_expected_revision integer,p_candidate_kind text,p_evaluations jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.m9_interview_assignments%ROWTYPE; prior talent_private.m9_interviewer_scores%ROWTYPE; framework jsonb; next_revision integer;
BEGIN
 IF p_request_id IS NULL OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid OR p_expected_revision IS NULL
  OR p_expected_revision<0 OR p_expected_revision>=2147483647 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid scorecard.'; END IF;
 a:=talent_private.m9_i_assigned(p_id,p_candidate_kind,true);
 SELECT i.framework INTO framework FROM talent_private.interviews i WHERE i.id=a.interview_id;
 IF talent_private.m9_i_evaluations(framework,p_evaluations) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid scorecard.'; END IF;
 SELECT * INTO prior FROM talent_private.m9_interviewer_scores WHERE request_id=p_request_id;
 IF FOUND THEN
  IF prior.assignment_id<>a.id OR prior.actor_id<>auth.uid() OR prior.revision<>p_expected_revision+1 OR prior.evaluations<>p_evaluations THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Scorecard request conflict.'; END IF;
  RETURN talent_private.m9_i_score_json(a.id,prior.revision);
 END IF;
 IF a.score_revision<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Scorecard changed.'; END IF;
 next_revision:=a.score_revision+1;
 UPDATE talent_private.m9_interview_assignments SET score_revision=next_revision WHERE id=a.id;
 INSERT INTO talent_private.m9_interviewer_scores(assignment_id,revision,request_id,actor_id,evaluations)
 VALUES(a.id,next_revision,p_request_id,auth.uid(),p_evaluations);
 INSERT INTO talent_private.m9_interviewer_events(assignment_id,client_id,job_id,interview_id,interviewer_id,action,actor_id,revision)
 VALUES(a.id,a.client_id,a.job_id,a.interview_id,a.interviewer_id,'score_submitted',auth.uid(),next_revision);
 RETURN talent_private.m9_i_score_json(a.id,next_revision);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Scorecard request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.m9_interviewer_submit(uuid,uuid,integer,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_interviewer_list(p_candidate_kind text,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; row_id uuid; a talent_private.m9_interview_assignments%ROWTYPE; items jsonb:='[]'::jsonb; n integer:=0;
BEGIN
 PERFORM talent_private.m9_i_gate(p_candidate_kind,true);
 IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
 actor:=talent_private.m9_lock_actor();
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734111));
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN PERFORM talent_private.m9_lock_admin(); END IF;
 FOR row_id IN SELECT x.id FROM talent_private.m9_interview_assignments x
  JOIN talent_private.m9_grants g ON g.id=x.grant_id AND g.state='active' AND g.subject_id=actor AND g.subject_ref=actor
   AND g.role_name='interviewer' AND g.client_id=x.client_id AND g.job_id=x.job_id AND g.job_ref=x.job_id
  JOIN talent_private.m9_grants og ON og.id=x.owner_grant_id AND og.state='active' AND og.subject_id=x.owner_id AND og.subject_ref=x.owner_id
   AND og.role_name='recruiter' AND og.client_id=x.client_id AND og.job_id=x.job_id AND og.job_ref=x.job_id
  JOIN auth.users u ON u.id=x.owner_id AND u.email_confirmed_at IS NOT NULL AND u.deleted_at IS NULL
   AND (u.banned_until IS NULL OR u.banned_until<=statement_timestamp())
  JOIN public.talent_roles r ON r.id=x.job_id AND r.client_id=x.client_id AND r.owner_id=x.owner_id AND r.status='Active'
  JOIN talent_private.interviews i ON i.id=x.interview_id AND i.client_id=x.client_id AND i.job_id=x.job_id
   AND i.owner_id=x.owner_id AND i.candidate_kind=x.candidate_kind AND i.status<>'cancelled'
  JOIN talent_private.m9_interview_sources src ON src.interview_id=i.id AND src.candidate_kind=i.candidate_kind AND src.candidate_id=i.candidate_id AND src.cancelled_at IS NULL
  WHERE x.interviewer_id=actor AND x.subject_ref=actor AND x.owner_ref=x.owner_id AND x.job_ref=x.job_id
   AND x.grant_ref=x.grant_id AND x.owner_grant_ref=x.owner_grant_id AND x.state='active' AND x.candidate_kind=p_candidate_kind AND x.candidate_id=i.candidate_id
   AND ((x.candidate_kind='apply' AND x.apply_ref=x.candidate_id AND src.apply_ref=src.candidate_id)
     OR (x.candidate_kind='hunt' AND x.hunt_ref=x.candidate_id AND src.hunt_ref=src.candidate_id))
   AND ((p_candidate_kind='apply' AND EXISTS(SELECT 1 FROM public.talent_applications y WHERE y.id=i.candidate_id AND y.job_id=x.job_id))
     OR (p_candidate_kind='hunt' AND EXISTS(SELECT 1 FROM public.talent_hunt_candidates y WHERE y.id=i.candidate_id AND y.job_id=x.job_id)))
  ORDER BY x.job_id,x.id LIMIT 26 OFFSET p_offset
 LOOP
  n:=n+1;
  IF n<=25 THEN
   BEGIN
    a:=talent_private.m9_i_assigned(row_id,p_candidate_kind,false);
    items:=items||jsonb_build_array(talent_private.m9_i_assignment_json(a.id));
   EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL;
   END;
  END IF;
 END LOOP;
 RETURN jsonb_build_object('items',items,'has_more',n>25);
END $$;
REVOKE ALL ON FUNCTION public.m9_interviewer_list(text,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_interviewer_history(p_id uuid,p_candidate_kind text,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.m9_interview_assignments%ROWTYPE; items jsonb; more boolean;
BEGIN
 IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
 a:=talent_private.m9_i_assigned(p_id,p_candidate_kind,false);
 SELECT coalesce(jsonb_agg(talent_private.m9_i_score_json(a.id,t.revision) ORDER BY t.revision DESC),'[]'::jsonb) INTO items
 FROM (SELECT revision FROM talent_private.m9_interviewer_scores WHERE assignment_id=a.id ORDER BY revision DESC LIMIT 25 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_interviewer_scores WHERE assignment_id=a.id ORDER BY revision DESC OFFSET p_offset+25 LIMIT 1) INTO more;
 RETURN jsonb_build_object('items',items,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_interviewer_history(uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_owner_interview_assignments(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_candidate_kind text,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.interviews%ROWTYPE; items jsonb; more boolean;
BEGIN
 IF p_candidate_kind IS NULL OR p_candidate_kind NOT IN ('apply','hunt') OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid scope.'; END IF;
 item:=talent_private.m9_i_owner(p_client_id,p_job_id,p_interview_id,p_candidate_kind,false);
 SELECT coalesce(jsonb_agg(talent_private.m9_i_assignment_json(t.id) ORDER BY t.id),'[]'::jsonb) INTO items
 FROM (SELECT id FROM talent_private.m9_interview_assignments WHERE client_id=p_client_id AND job_id=p_job_id
  AND interview_id=p_interview_id AND owner_ref=auth.uid() ORDER BY id LIMIT 25 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_interview_assignments WHERE client_id=p_client_id AND job_id=p_job_id
  AND interview_id=p_interview_id AND owner_ref=auth.uid() ORDER BY id OFFSET p_offset+25 LIMIT 1) INTO more;
 RETURN jsonb_build_object('items',items,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_owner_interview_assignments(uuid,uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_owner_interviewer_scores(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_candidate_kind text,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.interviews%ROWTYPE; items jsonb:='[]'::jsonb; score_row record; n integer:=0;
BEGIN
 IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
 item:=talent_private.m9_i_owner(p_client_id,p_job_id,p_interview_id,p_candidate_kind,true);
 -- Lock returned assignment bindings to serialize subject deletion/detachment
 -- with disclosure. If detached first, the scope predicate is rechecked.
 FOR score_row IN SELECT s.assignment_id,s.revision FROM talent_private.m9_interviewer_scores s
  JOIN talent_private.m9_interview_assignments a ON a.id=s.assignment_id WHERE a.client_id=p_client_id AND a.job_id=p_job_id
  AND a.interview_id=p_interview_id AND a.owner_ref=auth.uid() AND a.job_ref=a.job_id AND a.owner_grant_ref=a.owner_grant_id AND a.subject_ref=a.interviewer_id
  ORDER BY s.created_at DESC,s.assignment_id,s.revision DESC LIMIT 26 OFFSET p_offset FOR SHARE OF a
 LOOP
  n:=n+1;
  IF n<=25 THEN items:=items||jsonb_build_array(talent_private.m9_i_score_json(score_row.assignment_id,score_row.revision)); END IF;
 END LOOP;
 RETURN jsonb_build_object('items',items,'has_more',n>25);
END $$;
REVOKE ALL ON FUNCTION public.m9_owner_interviewer_scores(uuid,uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_owner_interview_assignment_history(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_candidate_kind text,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.interviews%ROWTYPE; events jsonb; more boolean;
BEGIN
 IF p_candidate_kind IS NULL OR p_candidate_kind NOT IN ('apply','hunt') OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid scope.'; END IF;
 item:=talent_private.m9_i_owner(p_client_id,p_job_id,p_interview_id,p_candidate_kind,false);
 SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY t.id DESC),'[]'::jsonb) INTO events FROM
  (SELECT e.id,e.assignment_id,e.client_id,e.job_id,e.interview_id,e.interviewer_id,e.action,e.actor_id,e.revision,e.created_at
   FROM talent_private.m9_interviewer_events e JOIN talent_private.m9_interview_assignments a ON a.id=e.assignment_id
   WHERE e.client_id=p_client_id AND e.job_id=p_job_id AND e.interview_id=p_interview_id AND a.owner_ref=auth.uid()
   ORDER BY e.id DESC LIMIT 25 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_interviewer_events e JOIN talent_private.m9_interview_assignments a ON a.id=e.assignment_id
  WHERE e.client_id=p_client_id AND e.job_id=p_job_id AND e.interview_id=p_interview_id AND a.owner_ref=auth.uid()
  ORDER BY e.id DESC OFFSET p_offset+25 LIMIT 1) INTO more;
 RETURN jsonb_build_object('events',events,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_owner_interview_assignment_history(uuid,uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_interview_assign(uuid,uuid,uuid,uuid,uuid,uuid,text),
 public.m9_interview_revoke(uuid,uuid,uuid,integer,uuid),public.m9_interviewer_get(uuid,text),
 public.m9_interviewer_submit(uuid,uuid,integer,text,jsonb),public.m9_interviewer_list(text,integer),
 public.m9_interviewer_history(uuid,text,integer),public.m9_owner_interview_assignments(uuid,uuid,uuid,text,integer),
 public.m9_owner_interviewer_scores(uuid,uuid,uuid,text,integer),public.m9_owner_interview_assignment_history(uuid,uuid,uuid,text,integer) TO authenticated;

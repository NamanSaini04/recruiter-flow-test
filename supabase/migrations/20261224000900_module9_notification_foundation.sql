-- Isolated, mock-only notification intents. This migration does not send
-- messages, choose recipients, or call an external provider. The gate is false
-- on installation and must never be enabled on a remote database. No events
-- that occurred while it was disabled are replayed. When explicitly enabled
-- locally, an enqueue error rolls back the source write in the same transaction.
CREATE TABLE talent_private.m9_notification_dev_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.m9_notification_dev_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_notification_dev_gate FROM PUBLIC,anon,authenticated,service_role;

-- IDs and scope only: no candidate name, address, assessment, evidence,
-- notification text, recipient, or real delivery state is stored here.
-- No retention/deletion policy is inferred by this prototype.
CREATE TABLE talent_private.m9_mock_notification_intents (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 event_type text NOT NULL CHECK (event_type IN ('new_applicant','interview_scheduled','manager_feedback_received')),
 source_parent uuid NOT NULL,
 source_id uuid NOT NULL,
 client_id uuid NOT NULL,
 job_id uuid NOT NULL,
 owner_id uuid NOT NULL,
 candidate_kind text NOT NULL CHECK (candidate_kind IN ('apply','hunt')),
 candidate_id uuid NOT NULL,
 state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','mock_processed')),
 mock_request_id uuid,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 mock_processed_at timestamptz,
 UNIQUE(event_type,source_parent,source_id),
 CHECK ((state='pending' AND mock_request_id IS NULL AND mock_processed_at IS NULL)
     OR (state='mock_processed' AND mock_request_id IS NOT NULL AND mock_processed_at IS NOT NULL))
);
CREATE INDEX m9_mock_notification_pending ON talent_private.m9_mock_notification_intents(id) WHERE state='pending';
REVOKE ALL ON talent_private.m9_mock_notification_intents FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.m9_mock_notification_intents_id_seq FROM PUBLIC,anon,authenticated,service_role;

-- Hold the gate row until commit so disabling serializes with an already
-- enabled enqueue or mock-processing transaction. An absent gate fails closed.
CREATE FUNCTION talent_private.m9_mock_notification_enabled() RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE active boolean;
BEGIN
 SELECT enabled INTO active FROM talent_private.m9_notification_dev_gate WHERE singleton FOR SHARE;
 RETURN active IS TRUE;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_mock_notification_enabled() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_enqueue_mock_notification(
 p_type text,p_parent uuid,p_source uuid,p_client uuid,p_job uuid,p_owner uuid,p_kind text,p_candidate uuid
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 INSERT INTO talent_private.m9_mock_notification_intents(event_type,source_parent,source_id,client_id,job_id,owner_id,candidate_kind,candidate_id)
 VALUES(p_type,p_parent,p_source,p_client,p_job,p_owner,p_kind,p_candidate)
 ON CONFLICT(event_type,source_parent,source_id) DO NOTHING;
 IF NOT FOUND THEN
  PERFORM 1 FROM talent_private.m9_mock_notification_intents
   WHERE event_type=p_type AND source_parent=p_parent AND source_id=p_source AND client_id=p_client
    AND job_id=p_job AND owner_id=p_owner AND candidate_kind=p_kind AND candidate_id=p_candidate;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source conflict.'; END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_enqueue_mock_notification(text,uuid,uuid,uuid,uuid,uuid,text,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Source rows are already subject to their existing authorization and
-- transactional checks. Derive the scope from those rows rather than from a
-- caller-supplied notification payload.
CREATE FUNCTION talent_private.m9_mock_new_applicant() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE client_id uuid; owner_id uuid;
BEGIN
 IF NOT talent_private.m9_mock_notification_enabled() THEN RETURN NEW; END IF;
 SELECT r.client_id,r.owner_id INTO client_id,owner_id FROM public.talent_roles r WHERE r.id=NEW.job_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source unavailable.'; END IF;
 PERFORM talent_private.m9_enqueue_mock_notification('new_applicant',NEW.job_id,NEW.id,client_id,NEW.job_id,owner_id,'apply',NEW.id);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_mock_new_applicant() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_mock_new_applicant AFTER INSERT ON public.talent_applications
FOR EACH ROW EXECUTE FUNCTION talent_private.m9_mock_new_applicant();

CREATE FUNCTION talent_private.m9_mock_interview_scheduled() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NOT talent_private.m9_mock_notification_enabled() OR NEW.status<>'scheduled' THEN RETURN NEW; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=NEW.job_id AND r.client_id=NEW.client_id AND r.owner_id=NEW.owner_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source unavailable.'; END IF;
 PERFORM talent_private.m9_enqueue_mock_notification('interview_scheduled',NEW.job_id,NEW.id,NEW.client_id,NEW.job_id,NEW.owner_id,NEW.candidate_kind,NEW.candidate_id);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_mock_interview_scheduled() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_mock_interview_scheduled AFTER INSERT ON talent_private.interviews
FOR EACH ROW EXECUTE FUNCTION talent_private.m9_mock_interview_scheduled();

CREATE FUNCTION talent_private.m9_mock_manager_feedback() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.manager_access%ROWTYPE;
BEGIN
 IF NOT talent_private.m9_mock_notification_enabled() THEN RETURN NEW; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=NEW.invitation_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source unavailable.'; END IF;
 PERFORM talent_private.m9_enqueue_mock_notification('manager_feedback_received',NEW.invitation_id,NEW.request_id,a.client_id,a.job_id,a.owner_id,NEW.candidate_kind,NEW.candidate_id);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_mock_manager_feedback() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_mock_manager_feedback AFTER INSERT ON talent_private.manager_feedback
FOR EACH ROW EXECUTE FUNCTION talent_private.m9_mock_manager_feedback();

-- These service-role-only functions operate entirely inside PostgreSQL. They
-- implement a deterministic mock receipt, not delivery or an email queue.
-- Ordinary authenticated/anonymous clients cannot list or process intents.
CREATE FUNCTION public.m9_list_mock_notification_intents(p_limit integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE items jsonb;
BEGIN
 IF NOT talent_private.m9_mock_notification_enabled() THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Mock notifications unavailable.'; END IF;
 IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 50 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid request.'; END IF;
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',q.id,'event_type',q.event_type,'client_id',q.client_id,'job_id',q.job_id,
    'candidate_kind',q.candidate_kind,'candidate_id',q.candidate_id,'state',q.state) ORDER BY q.id),'[]'::jsonb) INTO items
 FROM (SELECT * FROM talent_private.m9_mock_notification_intents WHERE state='pending' ORDER BY id LIMIT p_limit) q;
 RETURN jsonb_build_object('items',items);
END $$;
REVOKE ALL ON FUNCTION public.m9_list_mock_notification_intents(integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_process_mock_notification(p_id bigint,p_request_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.m9_mock_notification_intents%ROWTYPE;
BEGIN
 IF NOT talent_private.m9_mock_notification_enabled() THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Mock notifications unavailable.'; END IF;
 IF p_id IS NULL OR p_id<1 OR p_request_id IS NULL OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid request.'; END IF;
 SELECT * INTO item FROM talent_private.m9_mock_notification_intents WHERE id=p_id FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Mock notification unavailable.'; END IF;
 IF item.state='mock_processed' THEN
  IF item.mock_request_id IS DISTINCT FROM p_request_id THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Mock notification already processed.'; END IF;
 ELSE
  UPDATE talent_private.m9_mock_notification_intents SET state='mock_processed',mock_request_id=p_request_id,mock_processed_at=clock_timestamp() WHERE id=p_id;
 END IF;
 RETURN jsonb_build_object('id',p_id,'state','mock_processed','request_id',p_request_id);
END $$;
REVOKE ALL ON FUNCTION public.m9_process_mock_notification(bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_list_mock_notification_intents(integer),public.m9_process_mock_notification(bigint,uuid) TO service_role;

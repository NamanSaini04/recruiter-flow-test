-- Isolated-development mock-only completion intent for each committed
-- psychometric response version. This does not send, address, or construct
-- notifications and does not backfill historical versions. The existing
-- notification gate defaults off; never enable it on a remote database.
-- Apply during a quiet migration window: ALTER TABLE takes an exclusive lock.
ALTER TABLE talent_private.m9_mock_notification_intents
 DROP CONSTRAINT m9_mock_notification_intents_event_type_check;
ALTER TABLE talent_private.m9_mock_notification_intents
 ADD CONSTRAINT m9_mock_notification_intents_event_type_check
 CHECK (event_type IN ('new_applicant','interview_scheduled','manager_feedback_received','assessment_completed'));

CREATE FUNCTION talent_private.m9_mock_psych_completed() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE active boolean; a talent_private.psych_assignments%ROWTYPE;
BEGIN
 -- psych_submit already holds assignment/job/candidate locks. Do not wait for
 -- a gate toggler which may wait for these rows. NOWAIT rolls the source
 -- transaction back on contention; the caller may retry the same request ID.
 -- Holding the share lock until commit serializes a successful submission
 -- with gate disable; a missing gate is closed.
 SELECT enabled INTO active FROM talent_private.m9_notification_dev_gate
  WHERE singleton FOR SHARE NOWAIT;
 IF active IS DISTINCT FROM true THEN RETURN NEW; END IF;
 SELECT * INTO a FROM talent_private.psych_assignments WHERE id=NEW.assignment_id FOR SHARE NOWAIT;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r
  WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id FOR SHARE NOWAIT;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Notification source unavailable.'; END IF;
 PERFORM talent_private.m9_enqueue_mock_notification('assessment_completed',a.id,NEW.request_id,
  a.client_id,a.job_id,a.owner_id,a.candidate_kind,a.candidate_id);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_mock_psych_completed() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_mock_psych_completed AFTER INSERT ON talent_private.psych_response_versions
 FOR EACH ROW EXECUTE FUNCTION talent_private.m9_mock_psych_completed();

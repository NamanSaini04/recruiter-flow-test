-- For the LOCAL test database only. All fixture writes, including synthetic
-- auth.users and auth.sessions rows, are rolled back. No real sessions touched.
BEGIN;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';

DO $setup$
DECLARE
    a uuid := gen_random_uuid();
    b uuid := gen_random_uuid();
    sid uuid := gen_random_uuid();
    control_sid uuid := gen_random_uuid();
    expired_sid uuid := gen_random_uuid();
    missing_sid uuid := gen_random_uuid();
BEGIN
    IF current_user <> 'postgres' THEN
        RAISE EXCEPTION 'Expected local postgres administrator.';
    END IF;
    IF (SELECT count(*) FROM pg_policies
        WHERE schemaname='public'
          AND tablename IN ('talent_clients','talent_roles','talent_applications','talent_application_links')
          AND policyname='require_active_recruiter_session'
          AND permissive='RESTRICTIVE'
          AND roles=ARRAY['authenticated'::name] AND cmd='ALL')<>4 THEN
        RAISE EXCEPTION 'Expected four restrictive session policies.';
    END IF;
    IF NOT has_function_privilege('authenticated','talent_private.active_recruiter_session()','EXECUTE')
       OR has_function_privilege('anon','talent_private.active_recruiter_session()','EXECUTE')
       OR has_table_privilege('authenticated','auth.sessions','SELECT')
       OR has_table_privilege('anon','auth.sessions','SELECT') THEN
        RAISE EXCEPTION 'Unexpected session helper or auth.sessions privileges.';
    END IF;

    INSERT INTO auth.users(id,email)
    VALUES (a,a::text||'@example.invalid'),(b,b::text||'@example.invalid');
    INSERT INTO auth.sessions(id,user_id,created_at,updated_at,not_after)
    VALUES
        (sid,a,statement_timestamp(),statement_timestamp(),statement_timestamp()+interval '10 minutes'),
        (control_sid,a,statement_timestamp(),statement_timestamp(),statement_timestamp()+interval '10 minutes'),
        (expired_sid,a,statement_timestamp()-interval '1 hour',statement_timestamp()-interval '1 hour',statement_timestamp()-interval '1 minute');
    IF EXISTS(SELECT 1 FROM auth.sessions WHERE id=missing_sid) THEN
        RAISE EXCEPTION 'Unexpected test UUID collision.';
    END IF;
    PERFORM set_config('audit.actor',a::text,true);
    PERFORM set_config('audit.other',b::text,true);
    PERFORM set_config('audit.sid',sid::text,true);
    PERFORM set_config('audit.control_sid',control_sid::text,true);
    PERFORM set_config('audit.expired_sid',expired_sid::text,true);
    PERFORM set_config('audit.missing_sid',missing_sid::text,true);
    PERFORM set_config('audit.client',gen_random_uuid()::text,true);
    PERFORM set_config('audit.job',gen_random_uuid()::text,true);
END;
$setup$;

SET LOCAL ROLE authenticated;
DO $verify$
DECLARE
    a uuid := current_setting('audit.actor')::uuid;
    b uuid := current_setting('audit.other')::uuid;
    sid uuid := current_setting('audit.sid')::uuid;
    c uuid := current_setting('audit.client')::uuid;
    j uuid := current_setting('audit.job')::uuid;
    claims jsonb;
    label text;
    call_sql text;
    rows_changed bigint;
    passes integer := 0;
BEGIN
    PERFORM set_config('request.jwt.claim.sub',a::text,true);
    PERFORM set_config('request.jwt.claims',jsonb_build_object(
        'sub',a,'role','authenticated','session_id',sid)::text,true);
    IF auth.uid() IS DISTINCT FROM a OR NOT talent_private.active_recruiter_session() THEN
        RAISE EXCEPTION 'FAIL: live session not recognized.';
    END IF;
    passes := passes+1;
    RAISE NOTICE 'PASS: recognized active session';

    INSERT INTO public.talent_clients(id,owner_id,name)
        VALUES(c,a,'Session rehearsal '||c::text);
    INSERT INTO public.talent_roles(id,client_id,owner_id,title,location,status)
        VALUES(j,c,a,'Temporary session rehearsal','Test','Draft');
    IF NOT EXISTS(SELECT 1 FROM public.talent_clients WHERE id=c)
       OR NOT EXISTS(SELECT 1 FROM public.talent_roles WHERE id=j) THEN
        RAISE EXCEPTION 'FAIL: active session cannot read own rows.';
    END IF;
    passes := passes+2;
    RAISE NOTICE 'PASS: active session creates and reads own client';
    RAISE NOTICE 'PASS: active session creates and reads own draft job';

    UPDATE public.talent_roles SET title='Temporary rehearsal updated' WHERE id=j;
    GET DIAGNOSTICS rows_changed=ROW_COUNT;
    IF rows_changed<>1 THEN RAISE EXCEPTION 'FAIL: active draft update'; END IF;
    passes:=passes+1;
    RAISE NOTICE 'PASS: active session updates own draft';


    PERFORM set_config('request.jwt.claims',jsonb_build_object(
        'sub',a,'role','authenticated','session_id',current_setting('audit.control_sid'))::text,true);
    IF NOT talent_private.active_recruiter_session()
       OR NOT EXISTS(SELECT 1 FROM public.talent_clients WHERE id=c)
       OR NOT EXISTS(SELECT 1 FROM public.talent_roles WHERE id=j) THEN
        RAISE EXCEPTION 'FAIL: independent control session cannot access own rows.';
    END IF;
    passes:=passes+1;
    RAISE NOTICE 'PASS: independent control session active before revocation';
    PERFORM set_config('audit.passes',passes::text,true);
END;
$verify$;
RESET ROLE;
DO $revoke_fixture$
DECLARE
    affected bigint;
BEGIN
    DELETE FROM auth.sessions
    WHERE id=current_setting('audit.sid')::uuid
      AND user_id=current_setting('audit.actor')::uuid;
    GET DIAGNOSTICS affected=ROW_COUNT;
    IF affected<>1 THEN
        RAISE EXCEPTION 'Expected to delete exactly one synthetic session.';
    END IF;
END;
$revoke_fixture$;
SET LOCAL ROLE authenticated;
DO $verify$
DECLARE
    a uuid := current_setting('audit.actor')::uuid;
    b uuid := current_setting('audit.other')::uuid;
    sid uuid := current_setting('audit.sid')::uuid;
    c uuid := current_setting('audit.client')::uuid;
    j uuid := current_setting('audit.job')::uuid;
    claims jsonb;
    label text;
    call_sql text;
    rows_changed bigint;
    passes integer := current_setting('audit.passes')::integer;
BEGIN
    -- Test invalid claims, expired sessions, and the deleted synthetic session.
    FOR label,claims IN SELECT * FROM (VALUES
        ('missing session claim',jsonb_build_object('sub',a,'role','authenticated')),
        ('malformed session claim',jsonb_build_object('sub',a,'role','authenticated','session_id','not-a-uuid')),
        ('nonexistent session',jsonb_build_object('sub',a,'role','authenticated','session_id',current_setting('audit.missing_sid'))),
        ('wrong session owner',jsonb_build_object('sub',b,'role','authenticated','session_id',current_setting('audit.control_sid'))),
        ('expired session row',jsonb_build_object('sub',a,'role','authenticated','session_id',current_setting('audit.expired_sid'))),
        ('revoked session row',jsonb_build_object('sub',a,'role','authenticated','session_id',sid))
    ) AS cases(label,claims) LOOP
        PERFORM set_config('request.jwt.claim.sub',claims->>'sub',true);
        PERFORM set_config('request.jwt.claims',claims::text,true);
        IF talent_private.active_recruiter_session() THEN RAISE EXCEPTION 'FAIL guard: %',label; END IF;
        passes:=passes+1;
        IF EXISTS(SELECT 1 FROM public.talent_clients)
           OR EXISTS(SELECT 1 FROM public.talent_roles)
           OR EXISTS(SELECT 1 FROM public.talent_applications) THEN
            RAISE EXCEPTION 'FAIL hidden rows: %',label;
        END IF;
        passes:=passes+3;
        UPDATE public.talent_roles SET title='Should never happen' WHERE id=j;
        GET DIAGNOSTICS rows_changed=ROW_COUNT;
        IF rows_changed<>0 THEN RAISE EXCEPTION 'FAIL update: %',label; END IF;
        passes:=passes+1;
        BEGIN
            INSERT INTO public.talent_clients(id,owner_id,name)
                VALUES(gen_random_uuid(),(claims->>'sub')::uuid,'Denied session rehearsal');
            RAISE EXCEPTION 'FAIL insert: %',label;
        EXCEPTION WHEN insufficient_privilege THEN
            passes:=passes+1;
        END;
        -- For each invalid identity, all seven privileged RPCs must specifically
        -- fail with the new session error, not an unrelated validation failure.
        FOR call_sql IN SELECT unnest(ARRAY[
            'SELECT * FROM public.activate_requisition($1,$2,0,0)',
            'SELECT * FROM public.approve_competency_framework($1,$2,0)',
            'SELECT * FROM public.approve_screening_questionnaire($1,$2,0,0)',
            'SELECT * FROM public.get_application_link($1,$2)',
            'SELECT * FROM public.issue_application_link($1,$2)',
            'SELECT public.revoke_application_link($1,$2)',
            'SELECT * FROM public.save_screening_questionnaire($1,$2,0,0,''{}''::jsonb)'
        ]) LOOP
            BEGIN
                EXECUTE call_sql USING c,j;
                RAISE EXCEPTION 'FAIL RPC accepted invalid session: %',label;
            EXCEPTION WHEN SQLSTATE 'PT401' THEN
                IF SQLERRM <> 'Recruiter session expired or invalid.' THEN RAISE; END IF;
                passes:=passes+1;
            END;
        END LOOP;
        RAISE NOTICE 'PASS: % (13 guard, RLS and RPC checks)',label;
    END LOOP;
    -- Restore valid identity and verify rejected attempts did not alter fixture.
    PERFORM set_config('request.jwt.claim.sub',a::text,true);
    PERFORM set_config('request.jwt.claims',jsonb_build_object(
        'sub',a,'role','authenticated','session_id',current_setting('audit.control_sid'))::text,true);
    IF NOT talent_private.active_recruiter_session()
       OR NOT EXISTS(SELECT 1 FROM public.talent_roles WHERE id=j AND title='Temporary rehearsal updated') THEN
        RAISE EXCEPTION 'FAIL: valid session lost access or draft was changed.';
    END IF;
    passes:=passes+1;
    RAISE NOTICE 'PASS: independent session still sees unchanged draft after revocation';
    IF passes<>84 THEN RAISE EXCEPTION 'Unexpected check count %',passes; END IF;
    RAISE NOTICE 'Passed: %/84 active recruiter session checks',passes;
END;
$verify$;
RESET ROLE;
ROLLBACK;

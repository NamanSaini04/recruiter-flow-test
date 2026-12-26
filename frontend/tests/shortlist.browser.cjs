// Fictional public application through recruiter shortlist release. All API
// responses are mocked; this is not a Supabase, provider or export-content test.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const CLIENT = "10000000-0000-4000-8000-000000000001", JOB = "10000000-0000-4000-8000-000000000002", HUNT = "10000000-0000-4000-8000-000000000003", OWNER = "10000000-0000-4000-8000-000000000004", APP = "10000000-0000-4000-8000-000000000005", APP2 = "10000000-0000-4000-8000-000000000006", AID = "10000000-0000-4000-8000-000000000007", HID = "10000000-0000-4000-8000-000000000008", LINK = "10000000-0000-4000-8000-000000000013";
const framework = { competencies: [{ name: "Python", description: "Programming", weight: 100 }] };
const questionnaire = { questions: [{ competency_name: "Python", question: "Describe a project.", evaluation_guidance: "Look for examples." }] };
const apply = id => ({ id, job_id: JOB, candidate_name: `Fictional Applicant ${id.slice(-1)}`, candidate_email: "fictional@example.test", submitted_at: "2026-12-23T10:00:00Z", status: "Applied", answers: [{ question_id: 1, answer: "Built a fictional report." }] });
const hunt = { id: HUNT, job_id: JOB, source_url: "https://www.linkedin.com/in/fictional-person/", source_title: "Unverified profile title", source_provider: "recruiter_submitted", status: "Hunted", linked_application_id: null, link_revision: 0, created_by: OWNER, created_at: "2026-12-23T10:00:00Z" };
const captured = { model_id: "fictional-mock-only", assessment_id: AID, competency_revision: 1, framework, assessment_result: { competencies: [{ competency_name: "Python", score: 80, rationale: "Fictional rationale", evidence: [{ source: "screening", question_id: 1, quote: "Built a fictional report." }], missing_evidence: [] }] }, overall_score: 80, coverage: 100, overrides: [{ competency_name: "Python", score: 75, event_id: 1, reason:"Fictional review rationale", actor_id:OWNER, created_at:"2026-12-23T10:00:00Z" }], adjusted_overall_score: 75, adjusted_coverage: 100 };
const huntCaptured = { assessment_id: HID, competency_revision: 1, framework, assessment_result: { competencies: [{ competency_name: "Python", score: 60, rationale: "Fictional supplied evidence", evidence: [{ source: "recruiter_submitted_unverified", question_id: null, quote: "Built a fictional Python service." }], missing_evidence: [] }] }, overall_score: 60, coverage: 100, overrides: [{ competency_name: "Python", score: 65, event_id: 2 }], adjusted_overall_score: 65, adjusted_coverage: 100 };
const label = item => item.kind === "hunt" ? hunt.source_title : apply(item.id).candidate_name;
const INTERVIEW = "10000000-0000-4000-8000-000000000009", QUESTION = "10000000-0000-4000-8000-000000000010", ASSIGNMENT = "10000000-0000-4000-8000-000000000011", TEMPLATE = "10000000-0000-4000-8000-000000000012";
const interview = revision => ({id:INTERVIEW,candidate_kind:"apply",candidate_id:APP,status:"completed",revision,scheduled_at:"2026-12-29T10:00:00Z",duration_minutes:60,interviewer_name:"Fictional interviewer",notes:`Fictional interview notes version ${revision}`,questions:[{id:QUESTION,competency_name:"Python",question:"Describe a fictional project."}],answers:[{question_id:QUESTION,answer:"A fictional answer"}],evaluations:[{competency_name:"Python",rating:70,evidence:`Fictional interview evidence version ${revision}`,note:"Fictional note"}],framework_revision:1,framework,framework_approved_by:OWNER,framework_approved_at:"2026-12-23T10:00:00Z",created_by:OWNER,created_at:"2026-12-23T10:00:00Z",updated_by:OWNER,updated_at:"2026-12-23T10:00:00Z"});
const psych = {assignment_id:ASSIGNMENT,candidate_kind:"apply",candidate_id:APP,template_id:TEMPLATE,template_version:1,template_kind:"leadership",layer:"foundation",source_version:"fictional-demo-v1",source_kind:"fictional_demo",response_version:1,link_revision:0,status:"completed",submitted_at:"2026-12-23T10:00:00Z",result:{schema_version:1,source:"Fictional source",source_version:"fictional-demo-v1",layer:"foundation",validity:"Fictional demonstration only; not validated; not for hiring",leadership:{raw_score:30,core_index:66.67,comparison_index:6.67,band:"Solid",dimensions:Array.from({length:10},(_,i)=>({item_id:`fictional-${i}`,dimension:`Fictional dimension ${i}`,score:3}))},saboteur:null},validation_version:1};
async function main() {
  const url = new URL(process.env.TEST_URL || "http://127.0.0.1:13041");
  if (url.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(url.hostname) || url.username || url.password) throw new Error("Local frontend required.");
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage({ acceptDownloads: true }); page.setDefaultTimeout(12000);
  let mode = "ok", submitted = false, draft = { revision: 0, note: "", items: [] }, releases = [], events = [], cancelled = new Set(), exportPaths = [], held, releaseHeld, markHeld, interviewVersion = 2, reviewed = null, reviewMode = "enhanced", candidateReads = 0;
  function prepareHold() { held = new Promise(resolve => { markHeld = resolve; }); }
  const root = `/clients/${CLIENT}/jobs/${JOB}`, base = root + "/shortlist";
  const withLabels = d => ({ ...d, items: d.items.map(item => ({ ...item, label: label(item) })) });
  const preview = () => ({revision:draft.revision,fingerprint:draft.items.map(item=>({kind:item.kind,id:item.id,interview_version:item.id===APP?interviewVersion:null})),items:draft.items.map(item => ({ ...item, label:label(item), assessment:item.id===APP?structuredClone(captured):item.id===HUNT?structuredClone(huntCaptured):null, ...(item.id===APP?{interviews:[interview(interviewVersion)],psychometric:[structuredClone(psych)]}:item.id===HUNT?{interviews:[],psychometric:[]}:{} ) }))});
  await page.route("**/*", route => { const req = route.request(); return new URL(req.url()).origin === url.origin && !["fetch", "xhr"].includes(req.resourceType()) ? route.continue() : route.abort(); });
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):18080\//, async route => {
    const req = route.request(), parsed = new URL(req.url()), path = parsed.pathname, method = req.method();
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: { "access-control-allow-origin": "*", "access-control-allow-methods": "GET,POST,PUT,OPTIONS", "access-control-allow-headers": "authorization,content-type" } });
    let data, status = 200;
    if (path === `/public/requisitions/${LINK}` && method === "GET") {
      assert.equal(req.headers().authorization, undefined);
      data = {title:"Fictional Data Engineer", location:"Dubai", questions:[{question_id:1,question:"Describe a project."}]};
    } else if (path === `/public/requisitions/${LINK}/applications` && method === "POST") {
      assert.equal(req.headers().authorization, undefined);
      assert.equal(submitted, false, "The fictional application is submitted only once.");
      const body = req.postDataBuffer().toString("utf8");
      for (const value of ["Fictional Applicant 5", "fictional@example.test", "Built a fictional report.", "fictional.pdf", "privacy_acknowledged"]) assert.ok(body.includes(value));
      submitted = true; status = 202; data = {status:"received"};
    } else {
      assert.equal(req.headers().authorization, "Bearer fictional-recruiter-token");
    if (path === "/clients") data = [{ id: CLIENT, name: "Fictional Studio" }];
    else if (path === `/clients/${CLIENT}/jobs`) data = [{ id: JOB, client_id: CLIENT, owner_id: OWNER, title: "Data Engineer", location: "Dubai", status: "Active", competency_framework: framework, competency_revision: 1, competency_approved_at: "2026-12-23T10:00:00Z", competency_approved_by: OWNER, screening_questionnaire: questionnaire, screening_revision: 1, screening_competency_revision: 1, screening_approved_at: "2026-12-23T10:00:00Z", screening_approved_by: OWNER }];
    else if (path.endsWith("/application-link")) { data = {}; status = 404; }
    else if (path === root + "/applications") {candidateReads++; data = { applications: [...(submitted ? [apply(APP)] : []), apply(APP2)], has_more: false };}
    else if (path === root + "/hunt/candidates") { candidateReads++; if (mode === "source-denied") { status = 403; data = { detail: "Denied" }; } else data = { candidates: [hunt], has_more: false }; }
    else if (path === root + `/applications/${APP}/review` && mode === "held-nested-401") { markHeld(); await new Promise(resolve => { releaseHeld = resolve; }); status = 401; data = { detail: "Expired" }; }
    else if (path === root + `/applications/${APP}/review`) data = {application_id:APP,job_id:JOB,stage:"Applied",assessment_id:AID,overrides:[{competency_name:"Python",score:75,event_id:1}],events:[{id:1,action:"score_override",assessment_id:AID,competency_name:"Python",previous_value:80,updated_value:75,reason:"Fictional review rationale",actor_id:OWNER,created_at:"2026-12-23T10:00:00Z"}],has_more:false,adjusted_overall_score:75,adjusted_coverage:100};
    else if (path === root + `/applications/${APP}/assessment`) data = {assessment:{model_id:"fictional-mock-only",assessment_id:AID,application_id:APP,job_id:JOB,competency_revision:1,screening_revision:1,overall_score:80,coverage:100,assessment_result:captured.assessment_result}};
    else if (path === root + `/applications/${APP}/assessment-context`) data = {application_id:APP,job_id:JOB,competency_revision:1,screening_revision:1,competency_framework:framework};
    else if (path === root + `/hunt/candidates/${HUNT}/assessment`) data = {assessment:{...huntCaptured,candidate_id:HUNT,job_id:JOB,version:1,generated_by:OWNER,generated_at:"2026-12-23T10:00:00Z",model_id:"fictional-mock-only",rubric_version:"fictional-v1",competency_framework:framework,evidence_source:"recruiter_submitted_unverified",evidence_text:"Built a fictional Python service."},overrides:[{competency_name:"Python",score:65,event_id:2}],events:[],has_more:false,is_latest:true,adjusted_overall_score:65,adjusted_coverage:100};
    else if (path === root + "/interviews") data = {interviews:parsed.searchParams.get("candidate_id") === APP ? [interview(interviewVersion)] : [],has_more:false};
    else if (path === `/module9/interviewer${root}/interviews/${INTERVIEW}/scorecards`) data = {items:[{assignment_id:ASSIGNMENT,interview_id:INTERVIEW,client_id:CLIENT,job_id:JOB,candidate_kind:"apply",interviewer_id:TEMPLATE,revision:1,request_id:QUESTION,actor_id:TEMPLATE,created_at:"2026-12-23T10:00:00Z",evaluations:[{competency_name:"Python",rating:4,evidence:"Fictional separate interviewer evidence",note:""}]}],has_more:false};
    else if (path === base + "/capabilities" && method === "GET") { if (typeof mode === "number") { status = mode; data = {detail:"Unavailable"}; } else data = {review_mode:reviewMode}; }
    else if (path === base + "/draft" && method === "GET") { if (typeof mode === "number") { status = mode; data = { detail: "Unavailable" }; } else data = withLabels(draft); }
    else if (path === base + "/draft" && method === "PUT") {
      const body = req.postDataJSON(); assert.deepEqual(Object.keys(body).sort(), ["expected_revision", "items", "note"]); assert.ok(body.items.every(item => Object.keys(item).sort().join(",") === "id,kind,note"));
      if (mode === "held-save") { markHeld(); await new Promise(resolve => { releaseHeld = resolve; }); mode = "ok"; }
      if (mode === "save-conflict" || body.expected_revision !== draft.revision) { status = 409; data = { detail: "Changed" }; mode = "ok"; }
      else { draft = { revision: draft.revision + 1, note: body.note, items: body.items }; data = withLabels(draft); events.push({ id: events.length + 1, action: "draft_saved", actor_id: OWNER, created_at: "2026-12-23T10:00:00Z", revision: draft.revision, version: null, details: { added: body.items.map(({kind,id})=>({kind,id})), removed: [], item_notes_changed: [], shortlist_note_changed: true } }); }
    } else if (path === base + "/review" && method === "POST") {
      const body = req.postDataJSON(); assert.deepEqual(Object.keys(body), ["expected_revision"]);
      if (mode === "review-unavailable") { status = 503; data = {detail:"Unavailable"}; }
      else if (mode === "review-invalid") { status = 422; data = {detail:"Cannot export"}; }
      else if (mode === "review-large") { status = 413; data = {detail:"Too large"}; }
      else if (body.expected_revision !== draft.revision) { status = 409; data = {detail:"Changed"}; }
      else { reviewed = preview(); data = structuredClone(reviewed); }
    } else if (path === base + "/releases/reviewed" && method === "POST") {
      const body = req.postDataJSON();
      assert.deepEqual(body.fingerprint, reviewed.fingerprint);
      const existing = releases.find(x => x.release_id === body.request_id);
      if (existing) data = { revision: draft.revision, release: existing };
      else if (mode === "stale-release" || cancelled.has(body.request_id) || body.expected_revision !== draft.revision) { status = 409; data = { detail: "Changed" }; mode = "ok"; }
      else {
        const snapshot = { client_id: CLIENT, job_id: JOB, version: releases.length + 1, release_id: body.request_id, released_by: OWNER, released_at: "2026-12-23T10:00:00Z", draft_revision: draft.revision, note: draft.note, items: structuredClone(reviewed.items) };
        releases.push(snapshot); draft = { ...draft, revision: draft.revision + 1 }; data = { revision: draft.revision, release: snapshot };
        events.push({ id: events.length + 1, action: "released", actor_id: OWNER, created_at: snapshot.released_at, revision: draft.revision, version: snapshot.version, details: {} });
        if (mode === "ambiguous-release") { mode = "ok"; return route.abort(); }
      }
    } else if (path === base + "/releases" && method === "POST") {
      const body = req.postDataJSON(); assert.deepEqual(Object.keys(body).sort(),["expected_revision","request_id"]);
      if (reviewMode !== "legacy" || body.expected_revision !== draft.revision) {status=409;data={detail:"Changed"};}
      else {
        const items=draft.items.map(item=>({...item,label:label(item),assessment:item.id===APP?structuredClone(captured):item.id===HUNT?structuredClone(huntCaptured):null}));
        const snapshot={client_id:CLIENT,job_id:JOB,version:releases.length+1,release_id:body.request_id,released_by:OWNER,released_at:"2026-12-23T10:00:00Z",draft_revision:draft.revision,note:draft.note,items};
        releases.push(snapshot);draft={...draft,revision:draft.revision+1};data={revision:draft.revision,release:snapshot};
      }
    } else if (path === base + "/releases/reconcile" && method === "POST") {
      const body = req.postDataJSON(), existing = releases.find(x => x.release_id === body.request_id);
      if (mode === "reconcile-full") { status = 429; data = { detail: "Capacity unavailable" }; }
      else if (existing) data = { state: "completed", revision: draft.revision, release: existing };
      else { cancelled.add(body.request_id); data = { state: "cancelled" }; events.push({ id: events.length + 1, action: "release_cancelled", actor_id: OWNER, created_at: "2026-12-23T10:00:00Z", revision: draft.revision, version: null, details: { request_id: body.request_id, expected_revision: body.expected_revision } }); }
    } else if (path === base + "/releases" && method === "GET") data = { releases: releases.map(({version,release_id,released_at,released_by,draft_revision}) => ({version,release_id,released_at,released_by,draft_revision})), has_more: false };
    else if (path === base + "/history") data = { events: [...events].reverse(), has_more: false };
    else if (path.match(new RegExp(`^${base}/releases/[0-9]+/export$`))) {
      if (typeof mode === "string" && mode.startsWith("export-")) return route.fulfill({ status: Number(mode.slice(7)), contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify({ detail: "Unavailable" }) });
      exportPaths.push(path + parsed.search); const format = parsed.searchParams.get("format");
      return route.fulfill({ status: 200, contentType: format === "pdf" ? "application/pdf" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers: { "access-control-allow-origin": "*" }, body: `Fictional version ${path.split("/").at(-2)}` });
    } else if (path.match(new RegExp(`^${base}/releases/[0-9]+$`))) data = releases.find(x => x.version === Number(path.split("/").at(-1))) || {};
    else { status = 404; data = {}; }
    }
    return route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(data) }).catch(() => {});
  });
  async function openWorkspace() {
    await page.goto(url.href, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.evaluate(() => sessionStorage.setItem("session", "fictional-recruiter-token"));
    await page.goto(new URL("/workspace", url).href, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.getByText("View requisition details").click();
  }
  try {
    assert.equal(submitted, false);
    await page.goto(new URL(`/apply?token=${LINK}`, url).href, {waitUntil:"domcontentloaded"});
    await page.getByLabel("Full name").fill("Fictional Applicant 5");
    await page.getByLabel("Email address", {exact:true}).fill("fictional@example.test");
    await page.locator('input[type="file"]').setInputFiles({name:"fictional.pdf",mimeType:"application/pdf",buffer:Buffer.from("%PDF-1.4\nfictional fixture\n%%EOF")});
    await page.locator('textarea[name="answer_1"]').fill("Built a fictional report.");
    await page.locator('input[name="privacy_acknowledged"]').check();
    await page.getByRole("button", {name:"Submit application"}).click();
    await page.getByRole("heading", {name:"Application received"}).waitFor();
    assert.equal(submitted, true);
    await openWorkspace();
    const nav=page.getByRole("navigation",{name:"Recruitment journey"});
    await page.setViewportSize({width:320,height:720});
    assert.equal(await nav.evaluate(element=>element.scrollWidth<=element.clientWidth),true);
    await page.setViewportSize({width:1280,height:720});
    for(const [label,target] of [["Competencies","framework"],["Screening questions","screening"],["APPLY candidates","apply"],["HUNT candidates","hunt"],["Assessment review","assessment"],["Interviews","interviews"],["Shortlist","shortlist"]]){
      await nav.getByRole("button",{name:`Go to ${label}`}).click();assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute("data-journey-target")),target);
    }
    await page.evaluate(()=>document.querySelector('[data-journey-target="framework"]').setAttribute("data-journey-target","temporarily-unavailable"));
    await nav.getByRole("button",{name:"Go to Competencies"}).click();await nav.getByText("That section is unavailable for this job.").waitFor();
    await page.evaluate(()=>document.querySelector('[data-journey-target="temporarily-unavailable"]').setAttribute("data-journey-target","framework"));
    await nav.getByRole("button",{name:"Go to Requisition"}).click();assert.equal(await page.evaluate(()=>document.activeElement?.tagName),"SUMMARY");
    await nav.getByRole("button",{name:"Go to Comparison"}).click();
    assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute("data-journey-target")),"comparison");
    await nav.getByRole("button",{name:"Resume Comparison"}).waitFor();
    assert.equal(candidateReads,0);assert.equal(draft.revision,0);assert.equal(releases.length,0);
    const stored=await page.evaluate(()=>Object.entries(sessionStorage).filter(([key])=>key.startsWith("recruitment-journey:v1:")));
    assert.equal(stored.length,1);assert.equal(stored[0][1],"comparison");assert.equal(JSON.stringify(stored).includes("fictional-recruiter-token"),false);
    await page.reload({waitUntil:"domcontentloaded"});await page.getByText("View requisition details").click();
    await nav.getByRole("button",{name:"Resume Comparison"}).click();
    assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute("data-journey-target")),"comparison");
    assert.equal(candidateReads,0);
    const panel = page.getByRole("region", { name: "Shortlist management" });
    await page.getByRole("button", { name: "Load applicants" }).click();
    await page.getByRole("group",{name:"Fictional Applicant 5"}).getByRole("region",{name:"Candidate assessment"}).getByText("Assessment status and missing evidence have not been loaded.",{exact:false}).waitFor();
    const source = page.getByRole("region", { name: "HUNT candidates" });
    await source.getByRole("button", { name: "Load saved HUNT candidates" }).click();
    await source.getByRole("region",{name:"Independent HUNT assessment"}).getByText("Assessment status and missing evidence have not been loaded.",{exact:false}).waitFor();
    const comparison = page.getByRole("region", { name: "Candidate comparison" });
    await comparison.getByRole("button", { name: "Load APPLY applications" }).click();
    await comparison.getByLabel("Fictional Applicant 5").check();
    await comparison.getByRole("button", {name:"Load saved HUNT profiles"}).click();
    await comparison.getByLabel("Unverified profile title (unverified profile title)").check();
    await comparison.getByRole("button", {name:"Compare selected candidates"}).click();
    const comparisonTable=comparison.getByRole("table",{name:"Candidate assessment comparison"});
    await comparisonTable.getByText("Original AI score: 80 / 100.",{exact:false}).waitFor();
    await comparisonTable.getByText("Recruiter-adjusted score: 75 / 100",{exact:false}).waitFor();
    await comparisonTable.getByText("Recruiter-submitted evidence (unverified)",{exact:false}).waitFor();
    const interviewRegion=comparisonTable.getByRole("region",{name:"Interview records"}).nth(0);
    await interviewRegion.getByRole("button",{name:"Load interview records"}).click();
    await interviewRegion.getByText("Fictional interview evidence version 2",{exact:false}).waitFor();
    if (process.env.TEST_SEPARATE_INTERVIEWER === "true") {
      const separate=interviewRegion.getByRole("region",{name:"Separate interviewer scorecards"});
      await separate.getByRole("button",{name:"Load separate interviewer scorecards"}).click();
      await separate.getByText("Fictional separate interviewer evidence",{exact:false}).waitFor();
      await separate.getByText("4 / 5 (interviewer)",{exact:false}).waitFor();
    }
    const applyQueue=comparisonTable.getByRole("button",{name:`Queue Fictional Applicant 5 (APPLY ${APP}) for shortlist`});
    await applyQueue.click();assert.equal(await applyQueue.isDisabled(),true);
    const huntQueue=comparisonTable.getByRole("button",{name:`Queue Unverified profile title (HUNT ${HUNT}) for shortlist`});
    await huntQueue.click();assert.equal(await huntQueue.isDisabled(),true);
    await panel.getByRole("button",{name:"Remove Unverified profile title from queue"}).click();
    assert.equal(await huntQueue.isEnabled(),true);await huntQueue.click();
    assert.equal(draft.revision,0);assert.equal(releases.length,0);
    assert.equal(await comparisonTable.count(),1);
    await comparison.getByLabel("Fictional Applicant 6").check();
    await comparison.getByRole("button", { name: "Select these for shortlist draft" }).click();
    await panel.getByText("Queued from the workspace: 3 / 25.", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Load shortlist draft" }).click();
    await panel.getByRole("button", { name: "Add queued candidates to draft" }).click();
    await panel.getByLabel("Shortlist notes").fill("First fictional release");
    await panel.getByRole("group", { name: "APPLY: Fictional Applicant 5" }).getByLabel("Recruiter note").fill("Fictional recruiter note");
    await panel.getByText("Unsaved shortlist changes.",{exact:false}).waitFor();
    assert.equal(await page.evaluate(()=>{const event=new Event("beforeunload",{cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),true);
    await page.locator('[data-journey-target="shortlist"]').getByRole("button",{name:"Back to recruitment journey"}).click();
    assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute("aria-label")),"Recruitment journey");
    await nav.getByRole("button",{name:"Go to APPLY candidates"}).click();await nav.getByRole("button",{name:"Go to Shortlist"}).click();
    assert.equal(await panel.getByLabel("Shortlist notes").inputValue(),"First fictional release");assert.equal(await comparison.getByLabel("Fictional Applicant 6").isChecked(),true);
    await panel.getByRole("button", { name: "Save shortlist draft" }).click();
    await panel.getByText("Shortlist draft saved.", { exact: false }).waitFor();
    assert.equal(await page.evaluate(()=>{const event=new Event("beforeunload",{cancelable:true});window.dispatchEvent(event);return event.defaultPrevented;}),false);
    await nav.getByRole("button",{name:"Go to Shortlist"}).click();
    await page.reload({waitUntil:"domcontentloaded"});await page.getByText("View requisition details").click();
    await nav.getByRole("button",{name:"Resume Shortlist"}).click();
    await panel.getByRole("button",{name:"Load shortlist draft"}).click();
    await panel.getByText("Shortlist draft loaded at revision 1.",{exact:false}).waitFor();
    assert.equal(await panel.getByLabel("Shortlist notes").inputValue(),"First fictional release");
    assert.equal(await panel.getByRole("group",{name:"APPLY: Fictional Applicant 5"}).getByLabel("Recruiter note").inputValue(),"Fictional recruiter note");
    await panel.getByText("Queued from the workspace: 0 / 25.",{exact:false}).waitFor();
    for (const bad of ["review-invalid", "review-large"]) {
      mode=bad; await panel.getByRole("button", {name:"Review evidence for release"}).click();
      await panel.getByText("The selected evidence cannot be prepared", {exact:false}).waitFor();
      assert.equal(await panel.getByRole("button", {name:"Release shortlist",exact:true}).isDisabled(),true);
    }
    // A service failure cannot be interpreted as permission to use legacy mode.
    mode="review-unavailable"; await panel.getByRole("button", { name: "Review evidence for release" }).click();
    await panel.getByText("Shortlist service is unavailable", {exact:false}).waitFor();
    assert.equal(await panel.getByRole("checkbox", {name:"I choose to release this legacy shortlist",exact:false}).count(),0);
    mode="ok"; await panel.getByRole("button", {name:"Load shortlist draft"}).click();
    await panel.getByRole("button", { name: "Review evidence for release" }).click();
    await panel.getByLabel("Evidence review before release").getByText("Fictional interview evidence version 2", {exact:false}).waitFor();
    await panel.getByLabel("Evidence review before release").getByText("Separate interviewer scorecards are excluded.",{exact:false}).waitFor();
    await panel.getByRole("checkbox", { name: "I reviewed this exact evidence", exact: false }).check(); await panel.getByRole("button", { name: "Release shortlist", exact: true }).click();
    await panel.getByText("Shortlist version 1 released.", { exact: false }).waitFor();
    interviewVersion = 3;
    await panel.getByLabel("Shortlist notes").fill("Second fictional release"); await panel.getByRole("button", { name: "Save shortlist draft" }).click();
    await panel.getByRole("button", { name: "Review evidence for release" }).click();
    await panel.getByLabel("Evidence review before release").getByText("Fictional interview evidence version 3", {exact:false}).waitFor();
    await panel.getByRole("checkbox", { name: "I reviewed this exact evidence", exact: false }).check(); await panel.getByRole("button", { name: "Release shortlist", exact: true }).click();
    await panel.getByText("Shortlist version 2 released.", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Load released versions" }).click(); await panel.getByRole("button", { name: "View version 1", exact: false }).click();
    const snapshot = panel.getByLabel("Released shortlist snapshot");
    await snapshot.getByText("Shortlist notes: First fictional release").waitFor(); await snapshot.getByText("Recruiter note: Fictional recruiter note").waitFor();
    await snapshot.getByText("Original AI score: 80 / 100.", { exact: false }).waitFor();
    await snapshot.getByText("Recruiter-adjusted score: 75 / 100", { exact: false }).waitFor();
    await snapshot.getByText("Override reason: Fictional review rationale", {exact:false}).waitFor();
    await snapshot.getByText("Override reason and attribution were not captured", {exact:false}).waitFor();
    await snapshot.getByText("Recruiter-submitted evidence (unverified):", { exact: false }).waitFor();
    await snapshot.getByText("Original AI score: 60 / 100.", { exact: false }).waitFor();
    await snapshot.getByText("Fictional interview evidence version 2", {exact:false}).waitFor();
    assert.equal(await snapshot.getByText("Fictional interview evidence version 3", {exact:false}).count(),0);
    assert.equal(await snapshot.getByText("Fictional separate interviewer evidence", {exact:false}).count(),0);
    await snapshot.getByText("Separately attributed interviewer scorecards are not included in this release or its PDF and Excel exports.").waitFor();
    await snapshot.getByText("response version 1", {exact:false}).waitFor();
    await snapshot.getByText("Psychometric results were not captured.").waitFor();
    for (const [button, extension] of [["Download this version as PDF", "pdf"], ["Download this version as Excel", "xlsx"]]) {
      const waiting = page.waitForEvent("download"); await snapshot.getByRole("button", { name: button }).click(); const result = await waiting; assert.equal(result.suggestedFilename(), `shortlist-v1.${extension}`);
    }
    assert.deepEqual(exportPaths, [base + "/releases/1/export?format=pdf", base + "/releases/1/export?format=xlsx"]);
    // An explicitly unavailable review mode blocks new release but leaves
    // previously authorized immutable versions and both exports accessible.
    reviewMode = "unavailable";
    await panel.getByRole("button", { name: "Refresh shortlist draft" }).click();
    await panel.getByText("Shortlist release is unavailable. No release mode was selected.").waitFor();
    assert.equal(await panel.getByRole("button", { name: "Release shortlist", exact: true }).isDisabled(), true);
    assert.equal(await panel.getByRole("checkbox", {name:"I choose to release this legacy shortlist",exact:false}).count(),0);
    assert.equal(await panel.getByLabel("Shortlist notes").isEnabled(), true);
    await panel.getByLabel("Shortlist notes").fill("Fictional draft while review is unavailable");
    await panel.getByRole("button", {name:"Save shortlist draft"}).click();
    await panel.getByText("Shortlist draft saved.", {exact:false}).waitFor();
    await panel.getByRole("button", { name: "Load released versions" }).click();
    await panel.getByRole("button", { name: "View version 1", exact: false }).click();
    await snapshot.getByText("Fictional interview evidence version 2", {exact:false}).waitFor();
    for (const [button, extension] of [["Download this version as PDF", "pdf"], ["Download this version as Excel", "xlsx"]]) {
      const waiting = page.waitForEvent("download"); await snapshot.getByRole("button", { name: button }).click();
      assert.equal((await waiting).suggestedFilename(), `shortlist-v1.${extension}`);
    }
    assert.deepEqual(exportPaths.slice(-2), [base + "/releases/1/export?format=pdf", base + "/releases/1/export?format=xlsx"]);
    reviewMode = "enhanced";
    await panel.getByRole("button", { name: "Refresh shortlist draft" }).click();
    await panel.getByRole("button", { name: "Review evidence for release" }).waitFor();
    mode = "export-422"; await snapshot.getByRole("button", { name: "Download this version as PDF" }).click(); await panel.getByText("The PDF cannot represent some text", { exact: false }).waitFor();
    mode = "export-413"; await snapshot.getByRole("button", { name: "Download this version as Excel" }).click(); await panel.getByText("This released snapshot is too large", { exact: false }).waitFor();
    mode = "export-429"; await snapshot.getByRole("button", { name: "Download this version as PDF" }).click(); await panel.getByText("Export capacity is busy", { exact: false }).waitFor(); mode = "ok";
    await panel.getByRole("button", { name: "Load shortlist audit history" }).click(); await panel.getByText("Draft saved", { exact: false }).first().waitFor();
    mode = "stale-release"; await panel.getByRole("button", { name: "Review evidence for release" }).click(); await panel.getByRole("checkbox", { name: "I reviewed this exact evidence", exact: false }).check(); await panel.getByRole("button", { name: "Release shortlist", exact: true }).click();
    await panel.getByText("Release was not confirmed.", { exact: false }).waitFor();
    // Only an opaque ID and revision survive a reload. Without the reviewed
    // fingerprint, the UI must resolve the pending request, never redispatch it.
    await page.reload({waitUntil:"domcontentloaded"}); await page.getByText("View requisition details").click();
    await panel.getByRole("button", {name:"Load shortlist draft"}).click();
    await panel.getByText("The original release context is no longer in memory", {exact:false}).waitFor();
    assert.equal(await panel.getByRole("button", {name:"Retry unconfirmed release"}).isDisabled(),true);
    const recoveryValues = await page.evaluate(() => Object.entries(sessionStorage).filter(([key]) => key.startsWith("shortlist-release:v1:")));
    assert.equal(recoveryValues.length,1); assert.deepEqual(Object.keys(JSON.parse(recoveryValues[0][1])).sort(), ["id","revision"]);
    mode = "reconcile-full"; await panel.getByRole("button", { name: "Resolve unconfirmed release" }).click();
    await panel.getByText("Release reconciliation capacity is unavailable.", { exact: false }).waitFor(); mode = "ok"; await panel.getByRole("button", { name: "Resolve unconfirmed release" }).click();
    await panel.getByText("The prior release request was cancelled", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Load shortlist audit history" }).click(); await panel.getByText("Cancelled release request", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Review evidence for release" }).click();
    await panel.getByRole("checkbox", { name: "I reviewed this exact evidence", exact: false }).check(); mode = "ambiguous-release"; await panel.getByRole("button", { name: "Release shortlist", exact: true }).click();
    await panel.getByText("Release could not be confirmed.", { exact: false }).waitFor(); await panel.getByRole("button", { name: "Resolve unconfirmed release" }).click();
    await panel.getByText("Previously requested shortlist version 3 was released.", { exact: false }).waitFor();
    // The server must explicitly report legacy mode. It is separately
    // disclosed, and the release contains no interview or psychometric data.
    reviewMode="legacy"; await panel.getByRole("button", {name:"Refresh shortlist draft"}).click();
    await panel.getByText("Legacy release captures the saved AI assessment", {exact:false}).waitFor();
    assert.equal(await panel.getByRole("button", {name:"Review evidence for release"}).count(),0);
    await panel.getByRole("checkbox", {name:"I choose to release this legacy shortlist",exact:false}).check();
    await panel.getByRole("button", {name:"Release shortlist",exact:true}).click();
    await panel.getByText("Shortlist version 4 released.",{exact:false}).waitFor();
    await panel.getByLabel("Released shortlist snapshot").getByText("Interview records were not captured.").first().waitFor();
    reviewMode="unavailable"; await panel.getByRole("button", {name:"Refresh shortlist draft"}).click();
    await panel.getByText("Shortlist release is unavailable.",{exact:false}).waitFor();
    assert.equal(await panel.getByRole("button", {name:"Release shortlist",exact:true}).isDisabled(),true);
    reviewMode="enhanced"; await panel.getByRole("button", {name:"Refresh shortlist draft"}).click();
    mode = 503; await panel.getByRole("button", { name: "Refresh shortlist draft" }).click(); await panel.getByText("Shortlist service is unavailable", { exact: false }).waitFor(); assert.equal(await panel.getByLabel("Released shortlist snapshot").count(), 0);
    mode = "ok"; await panel.getByRole("button", { name: "Load shortlist draft" }).click(); await panel.getByText("Editable draft", { exact: false }).waitFor();
    mode = "save-conflict"; await panel.getByLabel("Shortlist notes").fill("Conflicting note"); await panel.getByRole("button", { name: "Save shortlist draft" }).click(); await panel.getByText("The draft or assessment changed.", { exact: false }).waitFor();
    await panel.getByRole("button", { name: "Discard unsaved edits and reload" }).click();
    // A save may commit after the browser times out. Do not overwrite its late result.
    mode = "held-save"; prepareHold(); await panel.getByLabel("Shortlist notes").fill("Late fictional save"); await panel.getByRole("button", { name: "Save shortlist draft" }).click(); await held;
    await panel.getByText("The draft save could not be confirmed.", { exact: false }).waitFor({ timeout: 22000 });
    releaseHeld(); await page.waitForTimeout(300); assert.equal(await panel.getByRole("button", { name: "Save shortlist draft" }).isDisabled(), true);
    await panel.getByRole("button", { name: "Discard unsaved edits and reload" }).click(); await panel.getByLabel("Shortlist notes").waitFor();
    assert.equal(await panel.getByLabel("Shortlist notes").inputValue(), "Late fictional save");
    // An access denial from a source list also clears the shared queue and shortlist view.
    await page.getByRole("button", { name: "Load applicants" }).click();
    await source.getByRole("button", { name: "Load saved HUNT candidates" }).click();
    await page.getByRole("group", { name: "Fictional Applicant 5" }).getByRole("button", { name: "Select for shortlist draft" }).click();
    await panel.getByText("Queued from the workspace: 1 / 25.", { exact: false }).waitFor();
    // An old nested assessment/review 401 must not sign out the current scope
    // after a different panel invalidates the shared candidate view.
    mode = "held-nested-401"; prepareHold();
    await page.getByRole("group", { name: "Fictional Applicant 5" }).getByRole("button", { name: "Load or refresh review" }).click(); await held;
    mode = "source-denied";
    await page.evaluate(() => {
      window.__shortlistFrameViolations = [];
      window.__sampleShortlistFrames = true;
      function sample() {
        if (!window.__sampleShortlistFrames) return;
        const huntArea = document.querySelector('section[aria-label="HUNT candidates"]');
        const shortlistArea = document.querySelector('section[aria-label="Shortlist management"]');
        if (huntArea?.textContent.includes("Candidate access is unavailable.") &&
            (shortlistArea?.textContent.includes("Editable draft") || shortlistArea?.querySelector('[aria-label="Candidates queued for shortlist"]'))) {
          window.__shortlistFrameViolations.push("stale shortlist content after denial");
        }
        requestAnimationFrame(sample);
      }
      requestAnimationFrame(sample);
    });
    await source.getByRole("button", { name: "Load saved HUNT candidates" }).click(); await panel.getByText("Shortlist access is unavailable.", { exact: false }).waitFor();
    assert.equal(await panel.getByLabel("Candidates queued for shortlist").count(), 0); assert.equal(await panel.getByText("Editable draft", { exact: false }).count(), 0);
    releaseHeld(); await page.waitForTimeout(200);
    assert.ok(new URL(page.url()).pathname.endsWith("/workspace")); assert.equal(await page.evaluate(() => sessionStorage.getItem("session")), "fictional-recruiter-token");
    await page.waitForTimeout(200);
    assert.deepEqual(await page.evaluate(() => { window.__sampleShortlistFrames = false; return window.__shortlistFrameViolations; }), []);
    // Each authorization denial clears previously loaded shortlist data.
    for (const status of [401, 403, 404]) {
      mode = "ok"; await openWorkspace(); const area = page.getByRole("region", { name: "Shortlist management" });
      await page.getByRole("button", { name: "Load applicants" }).click();
      await page.getByRole("region", { name: "HUNT candidates" }).getByRole("button", { name: "Load saved HUNT candidates" }).click();
      const candidateComparison = page.getByRole("region", { name: "Candidate comparison" });
      await candidateComparison.getByRole("button", { name: "Load APPLY applications" }).click();
      await candidateComparison.getByLabel("Fictional Applicant 6").check();
      await candidateComparison.getByRole("button", { name: "Select these for shortlist draft" }).click();
      await area.getByRole("button", { name: "Load shortlist draft" }).click(); await area.getByText("Editable draft", { exact: false }).waitFor();
      await area.getByRole("button", { name: "Review evidence for release" }).click();
      await area.getByLabel("Evidence review before release").waitFor();
      mode = status; await area.getByRole("button", { name: "Refresh shortlist draft" }).click();
      if (status === 401) await page.waitForURL(/\/login(?:\?|$)/);
      else {
        await area.getByText("Shortlist access is unavailable.", { exact: false }).waitFor();
        assert.equal(await area.getByText("Editable draft", { exact: false }).count(), 0);
        assert.equal(await area.getByLabel("Evidence review before release").count(), 0);
        assert.equal(await page.getByRole("group", { name: "Fictional Applicant 5" }).count(), 0);
        assert.equal(await page.getByRole("group", { name: "Saved profile" }).count(), 0);
        assert.equal(await candidateComparison.getByLabel("Selected candidates").count(), 0);
        assert.equal(await area.getByLabel("Candidates queued for shortlist").count(), 0);
      }
    }
    await page.addInitScript(()=>{const original=Storage.prototype.getItem;Storage.prototype.getItem=function(key){if(String(key).startsWith("recruitment-journey:v1:"))throw new DOMException("Blocked","SecurityError");return original.call(this,key);};});
    mode="ok";await openWorkspace();
    await nav.getByText("Section recovery is unavailable. Navigation still works.").waitFor();
    await nav.getByRole("button",{name:"Go to Shortlist"}).click();
    assert.equal(await page.evaluate(()=>document.activeElement?.getAttribute("data-journey-target")),"shortlist");
    await nav.getByText("Section recovery is unavailable. Navigation still works.").waitFor();
    console.log("PASS: mocked fictional public application through recruiter shortlist selection, reviewed releases, selected-version exports, conflicts, recovery, audit and access clearing");
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });

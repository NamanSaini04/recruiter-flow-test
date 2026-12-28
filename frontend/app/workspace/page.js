"use client";

import { useState, useEffect, useRef } from "react";
import { Brand } from "../../components/Brand";
import { CompetencyEditor } from "../../components/CompetencyEditor";
import { ScreeningQuestionnaireEditor } from "../../components/ScreeningQuestionnaireEditor";
import { ManagerAccessControl } from "../../components/ManagerAccessControl";
import { ManagerOffboarding } from "../../components/ManagerOffboarding";
import { WorkspaceGettingStarted } from "../../components/WorkspaceGettingStarted";
import { RecruiterSetup } from "../../components/RecruiterSetup";
import { getRecruiterSetup, saveRecruiterSetup, setupMatches, validRecruiterSetupInput } from "../../components/recruiterSetupApi";

import {
  invitedStaging,
  request,
  signOutRecruiter,
  clearRecruiterSession,
  extractJDRequirements,
  JD_REQUIREMENT_FIELDS,
  prepareJDRequirements,
  generateCompetencies,
  prepareCompetencyFramework,
  approveCompetencyFramework,
} from "../../components/api";
import {
  browserLogoutStorage,
  isSessionEndStorageEvent,
  recordSessionEnd,
  sessionEndDestination,
} from "../../components/sessionSync";

const accessUnavailable = "Workspace access is unavailable. Your account may be awaiting a recruiter assignment, or existing access may have changed. Contact your administrator, then reload after access is restored.";

export default function Workspace() {
  const [token, setToken] = useState("");
  const [clients, setClients] = useState(null);
  const [clientsScope, setClientsScope] = useState(null);
  const [selected, select] = useState("");
  const [jobs, setJobs] = useState(null);
  const [jobsScope, setJobsScope] = useState(null);
  // Distinct object identities also fence A→B→A changes: an old request cannot
  // repopulate a scope merely because the same token/client appears again.
  const tokenScopeRef = useRef({ value: token });
  if (tokenScopeRef.current.value !== token) tokenScopeRef.current = { value: token };
  const tokenScope = tokenScopeRef.current;
  const [setupState, setSetupState] = useState(null);
  const [setupMessageState, setSetupMessageState] = useState(null);
  const [setupSavingState, setSetupSavingState] = useState(null);
  const [setupPendingState, setSetupPendingState] = useState(null);
  const setupSequence = useRef(0), setupLock = useRef(false), setupPending = useRef(null);
  const selectionTouched = useRef(null), clientsRef = useRef(null);
  clientsRef.current = clientsScope === tokenScope ? clients : null;
  const visibleSetup = setupState?.scope === tokenScope ? setupState : null;
  const setupSaving = setupSavingState?.scope === tokenScope && setupSavingState.value;
  const visiblePending = setupPendingState?.scope === tokenScope ? setupPendingState.operation : null;
  const setupMessage = setupMessageState?.scope === tokenScope ? setupMessageState.value : "";
  const workspaceKey = JSON.stringify([token, selected]);
  const workspaceScopeRef = useRef({ value: workspaceKey });
  if (workspaceScopeRef.current.value !== workspaceKey) workspaceScopeRef.current = { value: workspaceKey };
  const workspaceScope = workspaceScopeRef.current;
  const scopeCurrent = scope => workspaceScopeRef.current === scope;
  function setScopedJobs(scope, updater) {
    setJobs(previous => scopeCurrent(scope) ? updater(previous) : previous);
  }
  const [messageState, setMessageState] = useState(null);
  const [createdClientNotice, setCreatedClientNotice] = useState(null);
  const [busyState, setBusyState] = useState(null);
  const [errorState, setErrorState] = useState(null);
  // A successful client creation intentionally changes the selected client.
  // Carry only its notice across that one transition, never across a token.
  const message = createdClientNotice?.tokenScope === tokenScope && createdClientNotice.clientId === selected
    ? createdClientNotice.value : messageState?.scope === workspaceScope ? messageState.value : "";
  const busy = busyState?.scope === workspaceScope ? busyState.value : false;
  const error = errorState?.scope === workspaceScope ? errorState.value : false;
  function say(value) { if (scopeCurrent(workspaceScope)) { setCreatedClientNotice(null); setMessageState({scope:workspaceScope,value}); } }
  function setBusy(value) { if (scopeCurrent(workspaceScope)) setBusyState({scope:workspaceScope,value}); }
  function setError(value) { if (scopeCurrent(workspaceScope)) setErrorState({scope:workspaceScope,value}); }
  const [signingOut, setSigningOut] = useState(false);
  const signingOutRef = useRef(false);
  const [editingJobState, setEditingJob] = useState(null);
  const [editingJobScope, setEditingJobScope] = useState(null);
  const editingJob = editingJobScope === workspaceScope ? editingJobState : null;
  const [competencyDraft, setCompetencyDraft] = useState(null);

const competencyKey =
  selected + ":" + (editingJob?.id || "new");

const competencyRows =
  competencyDraft?.scope === workspaceScope && competencyDraft?.key === competencyKey
    ? competencyDraft.rows
    : (editingJob?.competency_framework?.competencies ?? [])
        .map((item) => ({
          ...item,
          weight: String(item.weight),
        }));

function changeCompetencyRows(rows) {
  setCompetencyDraft({
    scope: workspaceScope,
    key: competencyKey,
    rows,
  });
}

  function report(err) {
    if (signingOutRef.current || !scopeCurrent(workspaceScope)) return;
    if (err.status === 401) {
      sessionStorage.removeItem("session");
      window.location.replace("/login?expired=1");
      return;
    }
    setError(true);
    say(err.message);
  }
  useEffect(() => {
    function checkSession() {
      if (signingOutRef.current) return;
      const current = sessionStorage.getItem("session");
      if (!current) {
        window.location.replace("/login");
        return;
      }
      const ended = sessionEndDestination(current, browserLogoutStorage());
      if (ended) {
        signingOutRef.current = true;
        setSigningOut(true);
        setBusy(true);
        setToken("");
        setClients(null);
        select("");
        setJobs(null);
        setEditingJob(null);
        setCompetencyDraft(null);
        const cleared = clearRecruiterSession(sessionStorage);
        window.location.replace(cleared ? ended : "/login?logout=unconfirmed");
        return;
      }
      setToken(current);
    }
    function onStorage(event) {
      if (isSessionEndStorageEvent(event)) checkSession();
    }
    function onVisibility() {
      if (document.visibilityState === "visible") checkSession();
    }
    window.addEventListener("storage", onStorage);
    window.addEventListener("pageshow", checkSession);
    document.addEventListener("visibilitychange", onVisibility);
    checkSession();
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("pageshow", checkSession);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);
  useEffect(() => {
    if (!token || !visibleSetup || !["ready", "unavailable"].includes(visibleSetup.status)) return;
    let active = true;
    request("/clients", { token })
      .then((list) => {
        if (active && tokenScopeRef.current === tokenScope) {
          if (!Array.isArray(list)) throw new Error("Unexpected client response.");
          setClients(list);
          setClientsScope(tokenScope);
        }
      })
      .catch((err) => {
        if (active) report(err);
      });
    return () => {
      active = false;
    };
  }, [token, visibleSetup?.status]);
  useEffect(() => {
    if (!token) return;
    let active = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    setupSequence.current++; setupLock.current = false; setupPending.current = null;
    selectionTouched.current = null;
    setSetupPendingState(null); setSetupMessageState(null);
    setSetupState({scope:tokenScope, status:"loading", setup:null});
    select(""); setJobs(null);
    getRecruiterSetup(token, controller.signal)
      .then(setup => { if (active && tokenScopeRef.current === tokenScope) setSetupState({scope:tokenScope, status:"ready", setup}); })
      .catch(err => {
        if (!active || tokenScopeRef.current !== tokenScope) return;
        if (err.status === 401) { sessionStorage.removeItem("session"); window.location.replace("/login?expired=1"); return; }
        if (err.status === 403) {
          setSetupState({scope:tokenScope, status:"denied", setup:null});
          setSetupMessageState({scope:tokenScope, value:accessUnavailable});
          setClients(null); setClientsScope(null);
          select(""); setJobs(null); return;
        }
        setSetupState({scope:tokenScope, status:"unavailable", setup:null});
        setSetupMessageState({scope:tokenScope, value:"Saved setup is unavailable. Client selection may not persist; reload to try again."});
      }).finally(() => clearTimeout(timer));
    return () => { active = false; clearTimeout(timer); controller.abort(); setupSequence.current++; };
  }, [token]);
  useEffect(() => {
    if (clientsScope !== tokenScope || !Array.isArray(clients) || !visibleSetup || ["loading", "denied"].includes(visibleSetup.status) || selectionTouched.current === tokenScope) return;
    const saved = visibleSetup.setup?.selected_client_id;
    selectionTouched.current = tokenScope;
    if (visibleSetup.setup?.selected_client_unavailable || (saved && !clients.some(item => item.id === saved))) {
      select("");
      setSetupMessageState({scope:tokenScope, value:"Your previously selected client is unavailable. Choose an available client."});
      return;
    }
    if (visibleSetup.setup && !saved) {
      select("");
      if (clients.length) setSetupMessageState({scope:tokenScope, value:"Choose a client to continue."});
      return;
    }
    select(saved || clients[0]?.id || "");
  }, [clients, clientsScope, tokenScope, visibleSetup]);

  async function attemptSetup(operation) {
    if (setupLock.current || tokenScopeRef.current !== operation.scope) return;
    setupLock.current = true;
    setSetupSavingState({scope:operation.scope, value:true});
    setSetupMessageState({scope:operation.scope, value:""});
    const version = ++setupSequence.current;
    const current = () => tokenScopeRef.current === operation.scope && setupSequence.current === version && !signingOutRef.current;
    const timed = async action => {
      const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 10000);
      try { return await action(controller.signal); } finally { clearTimeout(timer); }
    };
    function finish(result) {
      if (!current()) return;
      setupPending.current = null; setSetupPendingState(null);
      setSetupState({scope:operation.scope, status:"ready", setup:result});
      if (operation.selectClient) {
        if (!Array.isArray(clientsRef.current) || !clientsRef.current.some(client => client.id === operation.selectClient)) {
          select(""); setJobs(null);
          setSetupMessageState({scope:operation.scope, value:"The selected client is unavailable. Reload the workspace."});
          return;
        }
        setJobs(null); setEditingJob(null); setCompetencyDraft(null); select(operation.selectClient);
      }
      setSetupMessageState({scope:operation.scope, value:operation.selectionOnly ? "Client selection saved." : "Workspace setup saved."});
    }
    try {
      const result = await timed(signal => saveRecruiterSetup(token, operation.desired, operation.previous, signal));
      finish(result);
    } catch (err) {
      if (!current()) return;
      if (err.status === 401) { setupPending.current = null; setSetupPendingState(null); sessionStorage.removeItem("session"); window.location.replace("/login?expired=1"); return; }
      if ([403, 404].includes(err.status)) {
        setupPending.current = null; setSetupPendingState(null);
        setSetupState({scope:operation.scope, status:"denied", setup:null});
        setSetupMessageState({scope:operation.scope, value:accessUnavailable});
        setClients(null); setClientsScope(null);
        select(""); setJobs(null); return;
      }
      if (err.status === 409) {
        setupPending.current = null; setSetupPendingState(null);
        setSetupState({scope:operation.scope, status:"unavailable", setup:null});
        setSetupMessageState({scope:operation.scope, value:"Workspace setup changed elsewhere. Reload before editing it again."});
        return;
      }
      if ([413, 422].includes(err.status)) {
        setupPending.current = null; setSetupPendingState(null);
        setSetupMessageState({scope:operation.scope, value:"Setup was not saved. Check the name and workspace details, then try again."});
        return;
      }
      try {
        const latest = await timed(signal => getRecruiterSetup(token, signal));
        if (!current()) return;
        if (setupMatches(latest, operation.desired, operation.previous)) { finish(latest); return; }
        if ((operation.previous && (!latest || latest.id !== operation.previous.id || latest.owner_id !== operation.previous.owner_id || latest.revision !== operation.previous.revision)) || (!operation.previous && latest)) {
          setupPending.current = null; setSetupPendingState(null);
          setSetupState({scope:operation.scope, status:"unavailable", setup:null});
          setSetupMessageState({scope:operation.scope, value:"Workspace setup changed elsewhere. Reload before editing it again."});
          return;
        }
      } catch (checkError) {
        if (!current()) return;
        if (checkError.status === 401) { setupPending.current = null; setSetupPendingState(null); sessionStorage.removeItem("session"); window.location.replace("/login?expired=1"); return; }
        if (checkError.status === 403) {
          setupPending.current = null; setSetupPendingState(null); setSetupState({scope:operation.scope, status:"denied", setup:null});
          setSetupMessageState({scope:operation.scope, value:accessUnavailable});
          setClients(null); setClientsScope(null);
          select(""); setJobs(null); return;
        }
      }
      setSetupMessageState({scope:operation.scope, value:"Setup could not be confirmed. Retry the same request or reload to check saved progress."});
    } finally {
      if (current()) { setupLock.current = false; setSetupSavingState({scope:operation.scope, value:false}); }
    }
  }

  function startSetup(displayName, workspaceName, selectedClient, selectClient = null, selectionOnly = false) {
    if (!visibleSetup || visibleSetup.status !== "ready" || setupLock.current || setupPending.current) return;
    if (visibleSetup.setup?.selected_client_unavailable && !selectedClient) {
      setSetupMessageState({scope:tokenScope, value:"Choose an available client before saving the workspace selection."});
      return;
    }
    if (!validRecruiterSetupInput(displayName, workspaceName, selectedClient || null)) {
      setSetupMessageState({scope:tokenScope, value:"Enter a valid recruiter name and workspace name without control characters."});
      return;
    }
    const previous = visibleSetup.setup;
    const operation = {scope:tokenScope, previous, selectClient, selectionOnly, desired:{display_name:displayName, workspace_name:workspaceName,
      selected_client_id:selectedClient || null, expected_revision:previous?.revision || 0}};
    setupPending.current = operation; setSetupPendingState({scope:tokenScope, operation});
    void attemptSetup(operation);
  }

  function chooseClient(id) {
    if (selected === id || setupSaving || visiblePending || busy) return;
    selectionTouched.current = tokenScope;
    if (visibleSetup?.status === "ready" && visibleSetup.setup) {
      startSetup(visibleSetup.setup.display_name, visibleSetup.setup.workspace_name, id, id, true);
    } else {
      setJobs(null); setEditingJob(null); setCompetencyDraft(null); select(id);
      setSetupMessageState({scope:tokenScope, value:"This client selection is not saved to a recruiter setup yet."});
    }
  }
  useEffect(() => {
    if (!selected || !token || clientsScope !== tokenScope || !Array.isArray(clients) || !clients.some(client => client.id === selected)) return;
    let active = true;
    request("/clients/" + selected + "/jobs", { token })
      .then((list) => {
        if (active && scopeCurrent(workspaceScope)) {
          if (!Array.isArray(list) || list.some(job => !job || job.client_id !== selected)) throw new Error("Unexpected requisition response.");
          setJobs(list);
          setJobsScope(workspaceScope);
        }
      })
      .catch((err) => {
        if (active && scopeCurrent(workspaceScope)) report(err);
      });
    return () => {
      active = false;
    };
  }, [selected, token, clientsScope, clients, workspaceScope, tokenScope]);

    async function uploadJd(event) {
  const input = event.currentTarget;
  const file = input.files?.[0];
  const form = input.form;
  input.value = "";

  if (!file || busy || !selected || !form) return;

  setBusy(true);
  setError(false);
  say("Extracting job description...");

  try {
    const formData = new FormData();
    formData.append("file", file);

    const result = await request(
      "/clients/" + selected + "/jd-text",
      {
        token,
        method: "POST",
        formData,
      }
    );

    if (typeof result.text !== "string") {
      throw new Error("Invalid document response.");
    }

    if (!form.isConnected) return;

    const description = form.elements.namedItem(
      "job_description"
    );

    if (!description) {
      throw new Error("Job description field not found.");
    }

    if (
      description.value.trim() &&
      !window.confirm("Replace the existing job description?")
    ) {
      say("Existing job description kept.");
      return;
    }

    description.value = result.text;
    say("Document extracted. Review before saving.");

  } catch (err) {
    report(err);
  } finally {
    setBusy(false);
  }
}

  async function extractJd(event) {
    const form = event.currentTarget.form;

    if (!form || busy || !selected || !token) return;

    const description = form.elements.namedItem(
      "job_description"
    );

    const text = description?.value.trim() ?? "";

    if (!text) {
      setError(false);
      say("Enter or upload a job description first.");
      return;
    }

    const controls = JD_REQUIREMENT_FIELDS.map((field) =>
      form.elements.namedItem("requirement_" + field)
    );

    if (controls.some((control) => !control)) {
      say("Requirement fields are unavailable.");
      return;
    }

    const before = controls.map((control) => control.value);

    if (
      before.some((value) => value.trim()) &&
      !window.confirm("Replace the current requirement fields?")
    ) {
      return;
    }

    setBusy(true);
    setError(false);
    say("AI is extracting job requirements...");

    try {
      const result = await extractJDRequirements(
        selected,
        text,
        token
      );

      if (!form.isConnected) return;

      if (
        description.value.trim() !== text ||
        controls.some(
          (control, index) => control.value !== before[index]
        )
      ) {
        say("Form changed during extraction. Please try again.");
        return;
      }

      JD_REQUIREMENT_FIELDS.forEach((field, index) => {
        controls[index].value = result[field].join("\n");
      });

      say("AI suggestions generated. Review before saving.");
    } catch (err) {
      report(err);
    } finally {
      setBusy(false);
    }
  }

async function generateJobCompetencies(event) {
  const form = event.currentTarget.form;

  if (busy || !selected || !form) return;

  if (
    competencyRows.length > 0 &&
    !window.confirm("Replace the existing competency framework?")
  ) {
    return;
  }

  setBusy(true);
  setError(false);
  say("Generating competency framework...");

  function snapshot() {
    return JSON.stringify(
      Array.from(form.elements)
        .filter((control) => control.name)
        .map((control) => [
          control.name,
          control.value,
        ])
    );
  }

  try {
    const original = snapshot();

    const raw = Object.fromEntries(
      new FormData(form)
    );

    const prepared = prepareJDRequirements(
      { ...raw },
      editingJob?.jd_requirements ?? null
    );

    const requirements = Object.hasOwn(
      prepared,
      "jd_requirements"
    )
      ? prepared.jd_requirements
      : editingJob?.jd_requirements ?? null;

    const framework = await generateCompetencies(
      selected,
      {
        title: raw.title,
        job_description: raw.job_description,
        hiring_manager_notes: raw.hiring_manager_notes,
        jd_requirements: requirements,
      },
      token
    );

    if (!form.isConnected) return;

    if (snapshot() !== original) {
      say("Requisition changed. Generate competencies again.");
      return;
    }

    changeCompetencyRows(
      framework.competencies.map((item) => ({
        ...item,
        weight: String(item.weight),
      }))
    );

    say("Competencies generated. Review and adjust them before saving.");

  } catch (err) {
    report(err);
  } finally {
    setBusy(false);
  }
}
  function hasValidCompetencyRevision(job) {
    return (
      Number.isInteger(job.competency_revision) &&
      job.competency_revision >= 0 &&
      job.competency_revision <= 2147483647
    );
  }

  function isCompetencyApproved(job) {
    return (
      hasValidCompetencyRevision(job) &&
      typeof job.competency_approved_by === "string" &&
      job.competency_approved_by.length > 0 &&
      typeof job.competency_approved_at === "string" &&
      Number.isFinite(Date.parse(job.competency_approved_at))
    );
  }

  async function approveSavedFramework(job) {
    if (
      busy ||
      editingJob !== null ||
      !token ||
      !selected ||
      job.client_id !== selected ||
      job.status !== "Draft" ||
      isCompetencyApproved(job) ||
      !hasValidCompetencyRevision(job) ||
      !job.competency_framework?.competencies?.length
    ) {
      return;
    }

    if (
      !window.confirm(
        "Approve the saved competency framework for " +
          job.title +
          "?"
      )
    ) {
      return;
    }

    const actionScope = workspaceScope;
    setBusy(true);
    say("");
    setError(false);

    try {
      const item = await approveCompetencyFramework(
        selected,
        job.id,
        job.competency_revision,
        token
      );

      if (!scopeCurrent(actionScope)) return;
      setScopedJobs(actionScope, (list) =>
        Array.isArray(list)
          ? list.map((current) =>
              current.id === item.id &&
              current.client_id === item.client_id
                ? item
                : current
            )
          : list
      );

      say("Competency framework approved successfully.");
    } catch (err) {
      if (!scopeCurrent(actionScope)) return;
      if (err.status === 409) {
        try {
          const latest = await request(
            "/clients/" +
              encodeURIComponent(selected) +
              "/jobs",
            { token }
          );

          if (!scopeCurrent(actionScope)) return;
          if (!Array.isArray(latest) || latest.some(item => !item || item.client_id !== selected)) {
            throw new Error("Unexpected requisition response.");
          }

          const refreshed = latest.find(
            (item) =>
              item.id === job.id &&
              item.client_id === selected
          );

          setScopedJobs(actionScope, (list) =>
            Array.isArray(list)
              ? list.flatMap((current) =>
                  current.id === job.id &&
                  current.client_id === selected
                    ? refreshed
                      ? [refreshed]
                      : []
                    : [current]
                ).sort((a, b) =>
                  a.title.localeCompare(b.title)
                )
              : list
          );

          setError(true);
          say(
            "Approval was not completed. Review the refreshed requisition before trying again."
          );
        } catch (refreshError) {
          if (!scopeCurrent(actionScope)) return;
          if (refreshError.status === 401) {
            report(refreshError);
          } else {
            setError(true);
            say(
              "Approval was not confirmed. Refresh the workspace and review the framework."
            );
          }
        }
      } else {
        report(err);
      }
    } finally {
      setBusy(false);
    }
  }

  async function submit(event, action) {
    event.preventDefault();
    if (busy || setupSaving || visiblePending || visibleSetup?.status === "denied") return;
    const form = event.currentTarget;
    const actionScope = workspaceScope;
    let body = Object.fromEntries(new FormData(form));
    setBusy(true);
    say("");
    setError(false);
    try {
         if (action === "job") {
         body = prepareJDRequirements(body,editingJob?.jd_requirements ?? null);
         const framework = prepareCompetencyFramework(
  competencyRows
);

const previousFramework = prepareCompetencyFramework(
  editingJob?.competency_framework?.competencies ?? []
);

if (
  JSON.stringify(framework) !==
  JSON.stringify(previousFramework)
) {
  body.competency_framework = framework;
}
         }


      if (action === "client") {
        const item = await request("/clients", { token, body });
        if (!scopeCurrent(actionScope)) return;
        setClients((list) => [...list, item]);
        setJobs(null);
        selectionTouched.current = tokenScope;
        select(item.id);
        if (visibleSetup?.status === "ready" && visibleSetup.setup) {
          startSetup(visibleSetup.setup.display_name, visibleSetup.setup.workspace_name, item.id, null, true);
        }
        setCreatedClientNotice({
          tokenScope,
          clientId: item.id,
          value: "Client added. Enter a role title and location to save the first draft.",
        });

      } else if (editingJob) {
  const changes = Object.fromEntries(
    Object.entries(body).filter(
      ([key, value]) =>
      key === "jd_requirements" ||
      value !== String(editingJob[key] ?? "")
    )
  );

  if (Object.keys(changes).length === 0) {
    say("No changes to save.");
    return;
  }

  const item = await request(
    "/clients/" + selected + "/jobs/" + editingJob.id,
    {
      token,
      body: changes,
      method: "PATCH",
    }
  );

  if (!scopeCurrent(actionScope)) return;
  setScopedJobs(actionScope, (list) =>
    list
      .map((job) => job.id === item.id ? item : job)
      .sort((a, b) => a.title.localeCompare(b.title))
  );

  setEditingJob(null);
  setCompetencyDraft(null);
  say("Requisition updated successfully.");
} else {
        const item = await request("/clients/" + selected + "/jobs", {
          token,
          body,
        });
        if (!scopeCurrent(actionScope)) return;
        setScopedJobs(actionScope, (list) =>
          [...list, item].sort((a, b) => a.title.localeCompare(b.title)),
        );
        say("Draft saved for " + client.name + ".");
      }
      form.reset();
      setCompetencyDraft(null);
    } catch (err) {
      if (scopeCurrent(actionScope)) report(err);
    } finally {
      setBusy(false);
    }
  }
  async function signOut() {
    if (signingOutRef.current || busy) return;
    signingOutRef.current = true;
    setSigningOut(true);
    setBusy(true);
    setToken("");
    setClients(null);
    select("");
    setJobs(null);
    setEditingJob(null);
    setCompetencyDraft(null);
    const current = token || sessionStorage.getItem("session") || "";
    const destination = await signOutRecruiter({
      token: current,
      storage: sessionStorage,
    });
    recordSessionEnd(current, browserLogoutStorage(), destination === "/login");
    window.location.replace(destination);
  }

  if (signingOut) {
    return (
      <main className="frame work">
        <p role="status">Signing out…</p>
      </main>
    );
  }

  const setupBlocked = !visibleSetup || ["loading", "denied"].includes(visibleSetup.status);
  const visibleClients = setupBlocked ? null : clientsScope === tokenScope ? clients : null;
  const visibleJobs = !setupBlocked && jobsScope === workspaceScope && Array.isArray(jobs) && jobs.every(job => job && job.client_id === selected) ? jobs : null;
  const client = visibleClients?.find((item) => item.id === selected);
  return (
    <>
      <Brand>
        <button className="nav-login" onClick={signOut} disabled={busy}>
          Sign out
        </button>
      </Brand>
      <main className="frame work">
        <span className="overline accent">Recruiter workspace</span>
        <h1>
          Client <em>workspace.</em>
        </h1>
        <p className="work-sub">
          Manage your clients and the roles you are preparing for them.
        </p>
        <div
          role="status"
          aria-live="polite"
          className={message ? "notice" : ""}
        >
          {message}{" "}
          {error && (
            <button
              className="link-button"
              onClick={() => window.location.reload()}
            >
              Reload workspace
            </button>
          )}
        </div>
        {visibleSetup?.status === "ready" ? <RecruiterSetup setup={visibleSetup.setup} saving={setupSaving} pending={visiblePending} message={setupMessage}
          onSave={(displayName, workspaceName) => startSetup(displayName, workspaceName, selected)}
          onRetry={() => { if (setupPending.current?.scope === tokenScope) void attemptSetup(setupPending.current); }} /> :
          <section className="panel workspace-setup" aria-label="Recruiter workspace setup"><h2>Recruiter workspace setup</h2>
            <p role="status">{setupMessage || "Loading workspace setup…"}</p>
            {visibleSetup?.status === "denied" && <button type="button" className="link-button" onClick={() => window.location.reload()}>Reload workspace</button>}</section>}
        {visibleSetup?.status !== "denied" && <>
        <WorkspaceGettingStarted clients={visibleClients} selectedClientId={selected} jobs={visibleJobs} failed={error || visibleSetup?.status === "denied"} onReviewDraft={id => {
          const details = document.getElementById(`requisition-details-${id}`);
          if (!details) return;
          details.open = true;
          details.querySelector("summary")?.focus();
          details.scrollIntoView({block:"start"});
        }} />
        <div className="work-grid">
          <aside className="panel">
            <h2>Clients</h2>
            {visibleClients === null ? (
              <p>Loading clients…</p>
            ) : visibleClients.length === 0 ? (
              <p className="muted">Add your first client below.</p>
            ) : (
              <div className="client-list">
                {visibleClients.map((item) => (
                  <button
                    key={item.id}
                    aria-pressed={selected === item.id}
                    disabled={busy || setupSaving || Boolean(visiblePending)}
                    onClick={() => {
                      if (selected !== item.id) {
                        say("");
                        setError(false);
                        chooseClient(item.id);
                      }
                    }}
                  >
                    {item.name}
                  </button>
                ))}
              </div>
            )}
            <form id="new-client-form" onSubmit={(event) => submit(event, "client")}>
              <label>
                New client name
                <input name="name" maxLength={160} required />
              </label>
              <button className="btn" disabled={busy || setupSaving || Boolean(visiblePending) || visibleClients === null}>
                Add client
              </button>
            </form>
          </aside>
          <section className="panel jobs-panel">
            {client ? (
              <>
                <span className="overline accent">Client brief</span>
                <h2>{client.name}</h2>
                <h3>Jobs</h3>
                {visibleJobs === null ? (
                  <p>Loading jobs…</p>
                ) : !visibleJobs.length ? (
                  <p className="muted">Your first draft will appear here.</p>
                ) : (
                  <ul className="job-list">
                    {visibleJobs.map((job) => (
  <li key={job.id}>
    <div>
      <strong>{job.title}</strong>
      <small>{job.location}</small>

      {/* Existing requisition details */}

      {job.status === "Draft" && (
        <button
          type="button"
          className="link-button"
          disabled={busy || editingJob !== null}
          onClick={() => {
            setEditingJob(job);
            setEditingJobScope(workspaceScope);
            setCompetencyDraft(null);
            say("");
            setError(false);
            document.getElementById("job-form")?.scrollIntoView();
          }}
        >
          Edit requisition
        </button>
      )}

    <details id={`requisition-details-${job.id}`} className="job-details">

      <summary>View requisition details</summary>
      {job.status === "Draft" && !job.competency_framework && <p>Edit the requisition to add a competency framework before preparing screening questions.</p>}

      {job.jd_requirements && (
  <div className="saved-jd-requirements">
    {[
      ["must_have", "Must-have requirements"],
      ["nice_to_have", "Nice-to-have requirements"],
      ["years_of_experience", "Years of experience"],
      ["industries", "Industries"],
      ["certifications", "Certifications"],
      ["languages", "Languages"],
    ].map(([field, label]) => (
      <div key={field}>
        <h4>{label}</h4>

        <p>
          {job.jd_requirements[field]?.length
            ? job.jd_requirements[field].join(" • ")
            : "Not specified"}
        </p>
      </div>
    ))}
  </div>
)}
      {job.employment_type && (
  <>
    <strong>Employment type</strong>
    <p>{job.employment_type}</p>
  </>
)}

{job.notice_period_days != null && (
  <>
    <strong>Maximum notice period</strong>
    <p>
      {job.notice_period_days === 0
        ? "Immediate (0 days)"
        : `${job.notice_period_days} days`}
    </p>
  </>
)}

{job.target_start_date && (
  <>
    <strong>Target start date</strong>
    <p>{job.target_start_date}</p>
  </>
)}

{job.number_of_openings != null && (
  <>
    <strong>Number of openings</strong>
    <p>{job.number_of_openings}</p>
  </>
)}
      {job.seniority_tier && (
  <div>
    <h4>Seniority tier</h4>
    <p>{job.seniority_tier}</p>
  </div>
)}

{job.salary_min != null && (
  <div>
    <h4>Minimum salary</h4>
    <p>{job.salary_min.toLocaleString("en-US")}</p>
  </div>
)}

{job.salary_max != null && (
  <div>
    <h4>Maximum salary</h4>
    <p>{job.salary_max.toLocaleString("en-US")}</p>
  </div>
)}

{job.salary_currency && (
  <div>
    <h4>Currency</h4>
    <p>{job.salary_currency}</p>
  </div>
)}

{job.salary_period && (
  <div>
    <h4>Salary period</h4>
    <p>{job.salary_period}</p>
  </div>
)}
      {job.department && (
  <div>
    <h4>Department</h4>
    <p>{job.department}</p>
  </div>
)}

{job.hiring_manager_name && (
  <div>
    <h4>Hiring manager name</h4>
    <p>{job.hiring_manager_name}</p>
  </div>
)}

{job.hiring_manager_email && (
  <div>
    <h4>Hiring manager email</h4>
    <p>{job.hiring_manager_email}</p>
  </div>
)}

      {job.job_description && (
        <div>
          <h4>Job description</h4>
          <p>{job.job_description}</p>
        </div>
      )}

      {job.hiring_manager_notes && (
        <div>
          <h4>Hiring manager notes</h4>
          <p>{job.hiring_manager_notes}</p>
        </div>
      )}
      {job.competency_framework?.competencies?.length > 0 && (
  <div className="competency-summary" data-journey-target="framework" tabIndex={-1}>
    <h4>Competency framework</h4>

    <ol>
      {job.competency_framework.competencies.map(
        (item) => (
          <li key={item.name}>
            <strong>
              {item.name} — {item.weight}%
            </strong>
            <p>{item.description}</p>
          </li>
        )
      )}
    </ol>

    <p>
      <strong>
        Total weight:{" "}
        {job.competency_framework.competencies.reduce(
          (total, item) => total + item.weight,
          0
        )}%
      </strong>
    </p>
      <div className="competency-approval">
    {isCompetencyApproved(job) ? (
      <p>
        <strong>Approved</strong>
        {" — "}
        {new Date(
          job.competency_approved_at
        ).toLocaleString()}
      </p>
    ) : (
      <>
        <p>
          <strong>Approval required</strong>
        </p>

        {job.status === "Draft" && (
          <button
            type="button"
            className="btn"
            disabled={
              busy ||
              editingJob !== null ||
              !hasValidCompetencyRevision(job) ||
              job.client_id !== selected
            }
            onClick={() => approveSavedFramework(job)}
          >
            Approve competency framework
          </button>
        )}
      </>
    )}
  </div>
</div>
)}
{(job.status === "Draft" || job.status === "Active") && (
  <ScreeningQuestionnaireEditor
    key={job.id}
    job={job}
    token={token}
    approved={isCompetencyApproved(job)}
    disabled={
      busy ||
      editingJob !== null ||
      job.client_id !== selected
    }
    onBusyChange={setBusy}
    onAuthError={report}
    onSaved={(item) =>
      setScopedJobs(workspaceScope, (list) =>
        Array.isArray(list)
          ? list.map((current) =>
              current.id === item.id &&
              current.client_id === item.client_id
                ? item
                : current
            )
          : list
      )
    }
  />
)}
{job.status !== "Active" && <ManagerAccessControl key={`manager-access:${job.id}`} job={job} token={token} disabled={busy || editingJob !== null || job.client_id !== selected} onAuthError={report} />}
{job.status !== "Active" && <ManagerOffboarding key={`manager-offboarding:${job.id}`} job={job} token={token} disabled={busy || editingJob !== null || job.client_id !== selected} onAuthError={report} />}
    </details>
</div>

                        <span className="draft">
                          <i />
                          {job.status}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                <form

                  id="job-form"
                  key={client.id+":"+(editingJob?.id||"new")}
                  onSubmit={(event) => submit(event, "job")}
                >
                  <h3>{editingJob ? "Edit requistion":"Create a draft job"}</h3>
                  <div className="field-row">
                    <label>
                      Role title
                      <input
  name="title"
  maxLength={160}
  required defaultValue={editingJob?.title ?? ""} />
                    </label>
                    <label>
                      Location
                      <input
  name="location"
  maxLength={160}
  required defaultValue={editingJob?.location ?? ""} />
                    </label>
                  </div>
                  <label>
                      Department
                      <input
                        name="department"
                        type="text"
                        maxLength={160} defaultValue={editingJob?.department ?? ""} />
                    </label>

                    <label>
                      Hiring manager name
                      <input
                        name="hiring_manager_name"
                        type="text"
                        maxLength={160} defaultValue={editingJob?.hiring_manager_name ?? ""} />
                    </label>

                    <label>
                      Hiring manager email
                      <input
                        name="hiring_manager_email"
                        type="email"
                        maxLength={254} defaultValue={editingJob?.hiring_manager_email ?? ""} />
                    </label>
                    <label>
  Seniority tier
  <select name="seniority_tier" defaultValue={editingJob?.seniority_tier ?? ""} >
    <option value="">Select seniority tier</option>
    <option value="Entry">Entry</option>
    <option value="Mid-Senior">Mid-Senior</option>
    <option value="Executive">Executive</option>
  </select>
</label>

<div className="field-row">
  <label>
    Minimum salary
    <input
      name="salary_min"
      type="number"
      min={0}
      max={2147483647}
      step={1} defaultValue={editingJob?.salary_min ?? ""} />
  </label>

  <label>
    Maximum salary
    <input
      name="salary_max"
      type="number"
      min={0}
      max={2147483647}
      step={1} defaultValue={editingJob?.salary_max ?? ""} />
  </label>
</div>

<div className="field-row">
  <label>
    Currency
    <input
      name="salary_currency"
      type="text"
      maxLength={3}
      pattern="[A-Z]{3}"
      placeholder="AED" defaultValue={editingJob?.salary_currency ?? ""} />
  </label>

  <label>
    Salary period
    <select name="salary_period" defaultValue={editingJob?.salary_period ?? ""} >
      <option value="">Select period</option>
      <option value="monthly">Monthly</option>
      <option value="annual">Annual</option>
    </select>
  </label>
</div>
<div className="field-row">
  <label>
    Employment type
    <select name="employment_type" defaultValue={editingJob?.employment_type ?? ""} >
      <option value="">Select employment type</option>
      <option value="Full-time">Full-time</option>
      <option value="Part-time">Part-time</option>
      <option value="Contract">Contract</option>
      <option value="Temporary">Temporary</option>
      <option value="Internship">Internship</option>
    </select>
  </label>

  <label>
    Maximum notice period (days)
    <input
      name="notice_period_days"
      type="number"
      min={0}
      max={2147483647}
      step={1} defaultValue={editingJob?.notice_period_days ?? ""} />
  </label>
</div>

<div className="field-row">
  <label>
    Target start date
    <input
      name="target_start_date"
      type="date" defaultValue={editingJob?.target_start_date ?? ""} />
  </label>

  <label>
    Number of openings
    <input
      name="number_of_openings"
      type="number"
      min={1}
      max={2147483647}
      step={1} defaultValue={editingJob?.number_of_openings ?? ""} />
  </label>
</div>
<label>
  Upload job description (PDF or DOCX)
  <input
    type="file"
    accept=".pdf,.docx"
    onChange={uploadJd}
    disabled={busy}
  />
  <small>Maximum file size: 5 MB.</small>
</label>
                  <label>
                      Job description
                      <textarea
                        name="job_description"
                        rows={6}
                        maxLength={10000} defaultValue={editingJob?.job_description ?? ""} />
                    </label>

                    <button
  type="button"
  className="btn"
  disabled={busy || !token || visibleJobs === null}
  onClick={extractJd}
>
  Extract requirements with AI
</button>

<div className="jd-requirements">
  <h3>Job requirements</h3>

  <p className="muted">
    Review the AI suggestions or enter requirements manually.
    Enter one requirement per line.
  </p>

  {[
    ["must_have", "Must-have requirements"],
    ["nice_to_have", "Nice-to-have requirements"],
    ["years_of_experience", "Years of experience"],
    ["industries", "Industries"],
    ["certifications", "Certifications"],
    ["languages", "Languages"],
  ].map(([field, label]) => (
    <label key={field}>
      {label}

      <textarea
        name={"requirement_" + field}
        rows={3}
        defaultValue={
          editingJob?.jd_requirements?.[field]?.join("\n") ?? ""
        }
        placeholder="One requirement per line"
      />
    </label>
  ))}
</div>

                    <label>
                      Hiring manager notes
                      <textarea
                        name="hiring_manager_notes"
                        rows={4}
                        maxLength={5000} defaultValue={editingJob?.hiring_manager_notes ?? ""} />
                    </label>
                    <CompetencyEditor
  rows={competencyRows}
  onChange={changeCompetencyRows}
  onGenerate={generateJobCompetencies}
  busy={busy}
/>
                  <button
  className="btn"
  disabled={busy || visibleJobs === null}
>
  {editingJob ? "Save changes" : "Save draft"}
</button>

{editingJob && (
  <button
    type="button"
    className="link-button"
    disabled={busy}
    onClick={() => {
      setEditingJob(null);
      setCompetencyDraft(null);
      say("");
      setError(false);
    }}
  >
    Cancel
  </button>
)}
                </form>
              </>
            ) : (
              <>
                <span className="overline accent">Job drafts</span>
                <h2>Your client briefs</h2>
                <p className="muted">
                  Select a client to view its jobs or create a draft.
                </p>
              </>
            )}
          </section>

        </div>
        </>}
      </main>
    </>
  );
}

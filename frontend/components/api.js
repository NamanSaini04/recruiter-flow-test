import { validCandidateTerms } from "./candidateTerms.js";
import { validCandidateContact } from "./candidateContact.js";

export const invitedStaging =
  process.env.NEXT_PUBLIC_INVITE_ONLY === "true";

const base = invitedStaging
  ? ""
  : process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function request(
  path,
  {
    token,
    body,
    method,
    formData,
    rawFile,
    responseType = "json",
    signal,
    referrerPolicy,
  } = {}
) {
  if ([body, formData, rawFile].filter(value => value !== undefined).length > 1) {
    throw new Error("Provide only one request body.");
  }
  if (rawFile !== undefined && !(rawFile instanceof Blob)) {
    throw new Error("Invalid file body.");
  }

  const options = {
    method: method ?? (
      body === undefined && formData === undefined && rawFile === undefined
        ? "GET"
        : "POST"
    ),
    cache: "no-store",
    ...(signal !== undefined && { signal }),
    ...(referrerPolicy !== undefined && { referrerPolicy }),
    headers: {
      ...(body !== undefined && {
        "Content-Type": "application/json",
      }),
      ...(rawFile !== undefined && { "Content-Type": "application/octet-stream" }),
      ...(token && { Authorization: "Bearer " + token }),
    },
    ...(rawFile !== undefined
      ? { body: rawFile }
      : formData !== undefined
      ? { body: formData }
      : body !== undefined
        ? { body: JSON.stringify(body) }
        : {}),
  };

  let response;

  try {
    response = await fetch(base + path, options);
  } catch {
    throw new Error(
      "Could not reach the workspace. Check your connection and try again."
    );
  }
    if (response.ok && responseType === "pdf") {
    const contentType = (
      response.headers.get("content-type") || ""
    ).split(";")[0].trim().toLowerCase();

    if (!["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"].includes(contentType)) {
      throw new Error("Invalid CV response.");
    }
    const limit = 10 * 1024 * 1024, length = response.headers.get("content-length");
    const cancel = () => { try { void response.body?.cancel().catch(() => {}); } catch {} };
    if (length !== null && (!/^\d+$/.test(length) || Number(length) < 1 || Number(length) > limit)) { cancel(); throw new Error("Invalid CV file size."); }
    if (!response.body?.getReader) throw new Error("CV cannot be safely read.");
    const reader = response.body.getReader(), chunks = [];
    let total = 0;
    try {
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        total += value.byteLength;
        if (total > limit) { void reader.cancel().catch(() => {}); throw new Error("Invalid CV file size."); }
        chunks.push(value);
      }
    } finally { reader.releaseLock(); }
    if (!total || (length !== null && total !== Number(length))) throw new Error("Invalid CV file size.");
    return new Blob(chunks, {type: contentType});
  }

  if (response.ok && (responseType === "shortlist-pdf" || responseType === "xlsx")) {
    const expected = responseType === "shortlist-pdf" ? "application/pdf" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    const contentType = (response.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    const cancelBody = () => { try { void response.body?.cancel().catch(() => {}); } catch {} };
    if (contentType !== expected) { cancelBody(); throw new Error("Invalid shortlist export response."); }
    const limit = 5 * 1024 * 1024, length = response.headers.get("content-length");
    if (length !== null && (!/^\d+$/.test(length) || Number(length) < 1 || Number(length) > limit)) { cancelBody(); throw new Error("Invalid shortlist export size."); }
    if (!response.body?.getReader) throw new Error("Shortlist export cannot be safely read.");
    const reader = response.body.getReader(), chunks = [];
    let total = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        total += value.byteLength;
        if (total > limit) { void reader.cancel().catch(() => {}); throw new Error("Invalid shortlist export size."); }
        chunks.push(value);
      }
    } finally { reader.releaseLock(); }
    if (total === 0) throw new Error("Invalid shortlist export size.");
    return new Blob(chunks, { type: expected });
  }

  const result = await response.json().catch(() => null);

  if (!response.ok) {
    const error = new Error(
      typeof result?.detail === "string"
        ? result.detail
        : "The request could not be completed. Please try again."
    );
    error.status = response.status;
    throw error;
  }

  if (result === null || typeof result !== "object") {
    throw new Error(
      "The workspace returned an unexpected response. Please try again."
    );
  }

  return result;
}

// Clear both browser-held recruiter credentials even when server logout fails.
export function clearRecruiterSession(storage) {
  let cleared = true;
  for (const key of ["session", "recruiter-invite-setup"]) {
    try {
      storage.removeItem(key);
    } catch {
      cleared = false;
    }
  }
  return cleared;
}

async function confirmedLogout(path, options, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const result = await request(path, {
      ...options,
      body: {},
      signal: controller.signal,
    });
    return result?.signed_out === true;
  } catch {
    // A 401 may come from the staging gate, not the session provider.
    // No unsuccessful request is treated as confirmed revocation.
    return false;
  } finally {
    clearTimeout(timer);
  }
}

export async function signOutRecruiter({ token, storage, timeoutMs = 25000 }) {
  let activeToken = token;
  if (!activeToken) {
    try {
      activeToken = storage.getItem("session");
    } catch {
      activeToken = "";
    }
  }
  const localCleared = clearRecruiterSession(storage);
  const serverConfirmed = activeToken
    ? await confirmedLogout("/logout", { token: activeToken }, timeoutMs)
    : false;
  // The staging cookie is required for the preceding protected API call.
  // Attempt to remove it even if server revocation was not confirmed.
  const stagingConfirmed = invitedStaging
    ? await confirmedLogout("/invitation/logout", {}, timeoutMs)
    : true;
  return localCleared && serverConfirmed && stagingConfirmed
    ? "/login"
    : "/login?logout=unconfirmed";
}

export const JD_REQUIREMENT_FIELDS = [
  "must_have",
  "nice_to_have",
  "years_of_experience",
  "industries",
  "certifications",
  "languages",
];

export async function extractJDRequirements(
  clientId,
  jobDescription,
  token
) {
  const result = await request(
    "/clients/" + encodeURIComponent(clientId) + "/jd-requirements",
    {
      token,
      method: "POST",
      body: {
        job_description: jobDescription,
      },
    }
  );

  const valid =
    result !== null &&
    typeof result === "object" &&
    !Array.isArray(result) &&
    Object.keys(result).length === JD_REQUIREMENT_FIELDS.length &&
    JD_REQUIREMENT_FIELDS.every(
      (field) =>
        Array.isArray(result[field]) &&
        result[field].length <= 30 &&
        result[field].every(
          (item) =>
            typeof item === "string" &&
            item.trim().length > 0 &&
            [...item].length <= 300
        )
    );

  if (!valid) {
    throw new Error(
      "AI returned invalid job requirements. Please try again."
    );
  }

  return result;
}

export function prepareJDRequirements(body, original = null) {
  const cleaned = { ...body };
  const requirements = {};

  for (const field of JD_REQUIREMENT_FIELDS) {
    const name = "requirement_" + field;

    if (!Object.hasOwn(cleaned, name)) {
      throw new Error("Requirement field is missing.");
    }

    const text = String(cleaned[name] ?? "");
    const previous = original?.[field] ?? [];

    requirements[field] =
      text === previous.join("\n")
        ? [...previous]
        : text
            .split(/\r?\n/)
            .map((item) => item.trim())
            .filter(Boolean);

    delete cleaned[name];

    if (
      requirements[field].length > 30 ||
      requirements[field].some(
        (item) => [...item].length > 300
      )
    ) {
      throw new Error(
        "Use at most 30 requirements per category and 300 characters per requirement."
      );
    }
  }

  const changed = JD_REQUIREMENT_FIELDS.some(
    (field) =>
      JSON.stringify(requirements[field]) !==
      JSON.stringify(original?.[field] ?? [])
  );

  if (changed) {
    cleaned.jd_requirements = JD_REQUIREMENT_FIELDS.some(
      (field) => requirements[field].length > 0
    )
      ? requirements
      : null;
  }

  return cleaned;
}

export function validateCompetencyFramework(value) {
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    Object.keys(value).length !== 1 ||
    !Array.isArray(value.competencies)
  ) {
    throw new Error("Invalid competency framework.");
  }

  if (
    value.competencies.length < 1 ||
    value.competencies.length > 10
  ) {
    throw new Error("Provide between 1 and 10 competencies.");
  }

  const names = new Set();
  let total = 0;

  const competencies = value.competencies.map((item) => {
    if (
      !item ||
      typeof item !== "object" ||
      Array.isArray(item) ||
      Object.keys(item).length !== 3 ||
      typeof item.name !== "string" ||
      typeof item.description !== "string"
    ) {
      throw new Error("Invalid competency.");
    }

    const name = item.name.trim();
    const description = item.description.trim();

    if (!name || [...name].length > 120) {
      throw new Error("Provide a valid competency name.");
    }

    if (!description || [...description].length > 500) {
      throw new Error("Provide a valid competency description.");
    }

    if (
      !Number.isInteger(item.weight) ||
      item.weight < 1 ||
      item.weight > 100
    ) {
      throw new Error(
        "Competency weights must be whole numbers between 1 and 100."
      );
    }

    const key = name.replace(/\s+/g, " ").toLowerCase();

    if (names.has(key)) {
      throw new Error("Competency names must be unique.");
    }

    names.add(key);
    total += item.weight;

    return {
      name,
      description,
      weight: item.weight,
    };
  });

  if (total !== 100) {
    throw new Error("Total competency weight must equal 100%.");
  }

  return { competencies };
}

export async function generateCompetencies(
  clientId,
  data,
  token
) {
  if (!clientId || !token) {
    throw new Error("Select a client and sign in first.");
  }

  const title = data?.title?.trim() || "";
  const description = data?.job_description?.trim() || "";

  if (!title || !description) {
    throw new Error(
      "Enter a role title and job description first."
    );
  }

  const body = {
    title,
    job_description: description,
    hiring_manager_notes:
      data.hiring_manager_notes?.trim() || null,
  };

  if (data.jd_requirements != null) {
    body.jd_requirements = data.jd_requirements;
  }

  const result = await request(
    "/clients/" + encodeURIComponent(clientId) + "/competencies",
    {
      token,
      method: "POST",
      body,
    }
  );

  const framework = validateCompetencyFramework(result);

  if (framework.competencies.length > 7) {
    throw new Error("Unexpected AI competency response.");
  }

  return framework;
}

export function prepareCompetencyFramework(rows) {
  if (!Array.isArray(rows)) {
    throw new Error("Invalid competency list.");
  }

  if (rows.length === 0) {
    return null;
  }

  return validateCompetencyFramework({
    competencies: rows.map((item) => {
      let weight = item.weight;

      if (
        typeof weight === "string" &&
        /^\d+$/.test(weight.trim())
      ) {
        weight = Number(weight.trim());
      }

      return {
        name: item.name,
        description: item.description,
        weight,
      };
    }),
  });
}

export async function approveCompetencyFramework(
  clientId,
  jobId,
  expectedRevision,
  token
) {
  if (!clientId || !jobId || !token) {
    throw new Error(
      "Select a saved requisition and sign in first."
    );
  }

  if (
    !Number.isInteger(expectedRevision) ||
    expectedRevision < 0 ||
    expectedRevision > 2147483647
  ) {
    throw new Error(
      "Invalid competency revision. Refresh the requisition."
    );
  }

  const result = await request(
    "/clients/" +
      encodeURIComponent(clientId) +
      "/jobs/" +
      encodeURIComponent(jobId) +
      "/competencies/approve",
    {
      token,
      method: "POST",
      body: {
        expected_revision: expectedRevision,
      },
    }
  );

  if (
    !result ||
    typeof result !== "object" ||
    Array.isArray(result) ||
    result.id !== jobId ||
    result.client_id !== clientId ||
    result.status !== "Draft" ||
    result.competency_revision !== expectedRevision ||
    typeof result.owner_id !== "string" ||
    !result.owner_id ||
    result.competency_approved_by !== result.owner_id ||
    typeof result.competency_approved_at !== "string" ||
    !Number.isFinite(Date.parse(result.competency_approved_at))
  ) {
    throw new Error(
      "Unexpected competency approval response."
    );
  }

  return {
    ...result,
    competency_framework: validateCompetencyFramework(
      result.competency_framework
    ),
  };
}

function validScreeningRevision(value) {
  return (
    Number.isInteger(value) &&
    value >= 0 &&
    value <= 2147483647
  );
}


export function prepareScreeningQuestionnaire(questionnaire) {
  if (
    !questionnaire ||
    typeof questionnaire !== "object" ||
    Array.isArray(questionnaire) ||
    Object.keys(questionnaire).length !== 1 ||
    !Array.isArray(questionnaire.questions)
  ) {
    throw new Error("Invalid screening questionnaire.");
  }

  if (
    questionnaire.questions.length < 1 ||
    questionnaire.questions.length > 20
  ) {
    throw new Error(
      "A questionnaire must contain 1 to 20 questions."
    );
  }

  const seen = new Set();

  const questions = questionnaire.questions.map((item) => {
    if (
      !item ||
      typeof item !== "object" ||
      Array.isArray(item) ||
      Object.keys(item).length !== 3 ||
      typeof item.competency_name !== "string" ||
      typeof item.question !== "string" ||
      typeof item.evaluation_guidance !== "string"
    ) {
      throw new Error("Invalid screening question.");
    }

    const competency_name = item.competency_name.trim();
    const question = item.question.trim();
    const evaluation_guidance =
      item.evaluation_guidance.trim();

    if (
      !competency_name ||
      Array.from(competency_name).length > 120 ||
      !question ||
      Array.from(question).length > 500 ||
      !evaluation_guidance ||
      Array.from(evaluation_guidance).length > 1000
    ) {
      throw new Error(
        "Complete all screening question fields within their limits."
      );
    }

    const normalized = question
      .replace(/\s+/gu, " ")
      .toLowerCase();

    if (seen.has(normalized)) {
      throw new Error(
        "Duplicate screening questions are not allowed."
      );
    }

    seen.add(normalized);

    return {
      competency_name,
      question,
      evaluation_guidance,
    };
  });

  return { questions };
}


export async function generateScreeningQuestionnaire(
  clientId,
  jobId,
  expectedRevision,
  token
) {
  if (!clientId || !jobId || !token) {
    throw new Error(
      "Select a saved requisition and sign in first."
    );
  }

  if (!validScreeningRevision(expectedRevision)) {
    throw new Error(
      "Invalid competency revision. Refresh the requisition."
    );
  }

  const result = await request(
    "/clients/" +
      encodeURIComponent(clientId) +
      "/jobs/" +
      encodeURIComponent(jobId) +
      "/screening-questionnaire/generate",
    {
      token,
      method: "POST",
      body: {
        expected_revision: expectedRevision,
      },
    }
  );

  if (
    !result ||
    typeof result !== "object" ||
    Array.isArray(result) ||
    result.competency_revision !== expectedRevision
  ) {
    throw new Error(
      "Invalid screening generation response."
    );
  }

  return {
    competency_revision: result.competency_revision,
    questionnaire: prepareScreeningQuestionnaire(
      result.questionnaire
    ),
  };
}


export async function saveScreeningQuestionnaire(
  clientId,
  jobId,
  expectedCompetencyRevision,
  expectedScreeningRevision,
  questionnaire,
  token
) {
  if (!clientId || !jobId || !token) {
    throw new Error(
      "Select a saved requisition and sign in first."
    );
  }

  if (
    !validScreeningRevision(expectedCompetencyRevision) ||
    !validScreeningRevision(expectedScreeningRevision)
  ) {
    throw new Error(
      "Invalid revision. Refresh the requisition."
    );
  }

  const prepared = prepareScreeningQuestionnaire(
    questionnaire
  );

  const result = await request(
    "/clients/" +
      encodeURIComponent(clientId) +
      "/jobs/" +
      encodeURIComponent(jobId) +
      "/screening-questionnaire/save",
    {
      token,
      method: "POST",
      body: {
        expected_competency_revision:
          expectedCompetencyRevision,
        expected_screening_revision:
          expectedScreeningRevision,
        questionnaire: prepared,
      },
    }
  );

  if (
    !result ||
    typeof result !== "object" ||
    Array.isArray(result) ||
    result.id !== jobId ||
    result.client_id !== clientId ||
    result.status !== "Draft" ||
    result.competency_revision !==
      expectedCompetencyRevision ||
    result.screening_competency_revision !==
      expectedCompetencyRevision ||
    !validScreeningRevision(result.screening_revision) ||
    result.screening_revision === 0 ||
    ![
      expectedScreeningRevision,
      expectedScreeningRevision + 1,
    ].includes(result.screening_revision) ||
    typeof result.owner_id !== "string" ||
    !result.owner_id ||
    result.competency_approved_by !== result.owner_id ||
    typeof result.competency_approved_at !== "string" ||
    !Number.isFinite(
      Date.parse(result.competency_approved_at)
    )
  ) {
    throw new Error(
      "Invalid screening save response."
    );
  }

  const saved = prepareScreeningQuestionnaire(
    result.screening_questionnaire
  );

  if (
    JSON.stringify(saved) !== JSON.stringify(prepared)
  ) {
    throw new Error(
      "The saved questionnaire does not match your changes."
    );
  }

  const approvedAt = result.screening_approved_at;
  const approvedBy = result.screening_approved_by;

  const unapproved =
    approvedAt === null && approvedBy === null;

  const validApproval =
    typeof approvedAt === "string" &&
    Number.isFinite(Date.parse(approvedAt)) &&
    approvedBy === result.owner_id;

  if (
    (!unapproved && !validApproval) ||
    (
      result.screening_revision >
        expectedScreeningRevision &&
      !unapproved
    )
  ) {
    throw new Error(
      "Invalid screening approval information."
    );
  }

  return result;
}


async function transitionScreeningRequisition(
  clientId,
  jobId,
  expectedCompetencyRevision,
  expectedScreeningRevision,
  token,
  activate
) {
  if (!clientId || !jobId || !token) {
    throw new Error(
      "Select a saved requisition and sign in first."
    );
  }

  if (
    !validScreeningRevision(expectedCompetencyRevision) ||
    !validScreeningRevision(expectedScreeningRevision) ||
    expectedScreeningRevision === 0
  ) {
    throw new Error(
      "Invalid screening revision. Refresh the requisition."
    );
  }

  const endpoint = activate
    ? "/activate"
    : "/screening-questionnaire/approve";

  const result = await request(
    "/clients/" +
      encodeURIComponent(clientId) +
      "/jobs/" +
      encodeURIComponent(jobId) +
      endpoint,
    {
      token,
      method: "POST",
      body: {
        expected_competency_revision:
          expectedCompetencyRevision,
        expected_screening_revision:
          expectedScreeningRevision,
      },
    }
  );

  if (
    !result ||
    typeof result !== "object" ||
    Array.isArray(result) ||
    result.id !== jobId ||
    result.client_id !== clientId ||
    result.status !== (activate ? "Active" : "Draft") ||
    result.competency_revision !== expectedCompetencyRevision ||
    result.screening_revision !== expectedScreeningRevision ||
    result.screening_competency_revision !==
      expectedCompetencyRevision ||
    typeof result.owner_id !== "string" ||
    !result.owner_id ||
    result.competency_approved_by !== result.owner_id ||
    result.screening_approved_by !== result.owner_id ||
    typeof result.competency_approved_at !== "string" ||
    !Number.isFinite(Date.parse(result.competency_approved_at)) ||
    typeof result.screening_approved_at !== "string" ||
    !Number.isFinite(Date.parse(result.screening_approved_at))
  ) {
    throw new Error(
      "Invalid requisition approval response."
    );
  }

  const competencies =
    result.competency_framework?.competencies;

  if (
    !Array.isArray(competencies) ||
    competencies.length === 0
  ) {
    throw new Error("Invalid competency framework.");
  }

  const questionnaire = prepareScreeningQuestionnaire(
    result.screening_questionnaire
  );

  const names = new Set(
    competencies.map((item) => item.name)
  );

  const covered = new Set(
    questionnaire.questions.map(
      (item) => item.competency_name
    )
  );

  if (
    [...names].some((name) => !covered.has(name)) ||
    [...covered].some((name) => !names.has(name))
  ) {
    throw new Error(
      "Screening questions do not match the competency framework."
    );
  }

  return result;
}


export async function approveScreeningQuestionnaire(
  clientId,
  jobId,
  expectedCompetencyRevision,
  expectedScreeningRevision,
  token
) {
  return transitionScreeningRequisition(
    clientId,
    jobId,
    expectedCompetencyRevision,
    expectedScreeningRevision,
    token,
    false
  );
}


export async function activateRequisition(
  clientId,
  jobId,
  expectedCompetencyRevision,
  expectedScreeningRevision,
  token
) {
  return transitionScreeningRequisition(
    clientId,
    jobId,
    expectedCompetencyRevision,
    expectedScreeningRevision,
    token,
    true
  );
}

function validApplicationToken(value) {
  return (
    typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)
  );
}

async function manageApplicationLink(
  clientId,
  jobId,
  token,
  action
) {
  if (!clientId || !jobId || !token) {
    throw new Error(
      "Select a requisition and sign in."
    );
  }

  const path =
    "/clients/" +
    encodeURIComponent(clientId) +
    "/jobs/" +
    encodeURIComponent(jobId) +
    "/application-link";

  const result = await request(
    action === "revoke" ? path + "/revoke" : path,
    {
      token,
      method: action === "get" ? "GET" : "POST",
    }
  );

  if (action === "revoke") {
    if (result?.revoked !== true) {
      throw new Error(
        "Application link revocation failed."
      );
    }

    return result;
  }

  if (
    action === "get" &&
    result?.token === null &&
    result?.issued_at === null
  ) {
    return result;
  }

  if (
    !validApplicationToken(result?.token) ||
    typeof result.issued_at !== "string" ||
    !Number.isFinite(Date.parse(result.issued_at))
  ) {
    throw new Error(
      "Invalid application link response."
    );
  }

  return result;
}

export function getApplicationLink(
  clientId,
  jobId,
  token
) {
  return manageApplicationLink(
    clientId,
    jobId,
    token,
    "get"
  );
}

export function issueApplicationLink(
  clientId,
  jobId,
  token
) {
  return manageApplicationLink(
    clientId,
    jobId,
    token,
    "issue"
  );
}

export function revokeApplicationLink(
  clientId,
  jobId,
  token
) {
  return manageApplicationLink(
    clientId,
    jobId,
    token,
    "revoke"
  );
}

export async function getPublicRequisition(
  applicationToken
) {
  if (!validApplicationToken(applicationToken)) {
    throw new Error("Invalid application link.");
  }

  const result = await request(
    "/public/requisitions/" +
      encodeURIComponent(applicationToken)
  );

  const allowedFields = [
    "title",
    "location",
    "department",
    "employment_type",
    "job_description",
    "questions",
  ];

  if (
    !result ||
    typeof result !== "object" ||
    Array.isArray(result) ||
    Object.keys(result).some(
      (key) => !allowedFields.includes(key)
    ) ||
    typeof result.title !== "string" ||
    typeof result.location !== "string" ||
    !Array.isArray(result.questions) ||
    result.questions.length === 0 ||
    result.questions.length > 20 ||
    result.questions.some(
      (item, index) =>
        !item ||
        typeof item !== "object" ||
        Object.keys(item).some(
          (key) =>
            !["question_id", "question"].includes(key)
        ) ||
        item.question_id !== index + 1 ||
        typeof item.question !== "string" ||
        !item.question.trim()
    )
  ) {
    throw new Error(
      "Invalid public requisition response."
    );
  }

  return result;
}

export async function submitCandidateApplication(
  applicationToken,
  formData
) {
  if (!validApplicationToken(applicationToken)) {
    throw new Error("Invalid application link.");
  }

  if (!(formData instanceof FormData)) {
    throw new Error("Invalid application data.");
  }

  const result = await request(
    `/public/requisitions/${encodeURIComponent(applicationToken)}/applications`,
    {
      method: "POST",
      formData,
    }
  );

  if (result?.status !== "received") {
    throw new Error("Application receipt could not be confirmed.");
  }

  return result;
}

function applicantPath(clientId, jobId) {
  if (
    !validApplicationToken(clientId) ||
    !validApplicationToken(jobId)
  ) {
    throw new Error("Invalid requisition.");
  }

  return (
    "/clients/" +
    encodeURIComponent(clientId) +
    "/jobs/" +
    encodeURIComponent(jobId) +
    "/applications"
  );
}

export async function getJobApplications(
  clientId,
  jobId,
  token,
  offset = 0
) {
  if (!token) {
    throw new Error("Authentication required.");
  }

  if (!Number.isInteger(offset) || offset < 0) {
    throw new Error("Invalid applicant offset.");
  }

  const result = await request(
    applicantPath(clientId, jobId) +
      "?limit=25&offset=" + offset,
    { token }
  );

  if (
    !Array.isArray(result?.applications) ||
    result.applications.length > 25 ||
    typeof result.has_more !== "boolean"
  ) {
    throw new Error("Invalid applicant response.");
  }

  for (const item of result.applications) {
    if (
      !validApplicationToken(item?.id) ||
      item.job_id !== jobId ||
      typeof item.candidate_name !== "string" ||
      typeof item.candidate_email !== "string" ||
      !validCandidateTerms(item) ||
      !validCandidateContact(item) ||
      !["Applied", "Screening", "Under Review", "Interview", "Shortlist", "Offer", "Hired", "Rejected"].includes(item.status) ||
      !Array.isArray(item.answers) ||
      item.answers.length < 1 ||
      item.answers.length > 20 ||
      !item.answers.every(
        (answer, index) =>
          answer?.question_id === index + 1 &&
          typeof answer.answer === "string" &&
          answer.answer.trim().length > 0
      )
    ) {
      throw new Error("Invalid applicant data.");
    }
  }

  return result;
}

export const CANDIDATE_TRANSITIONS = {
  Applied: ["Screening", "Rejected"], Screening: ["Under Review", "Rejected"],
  "Under Review": ["Interview", "Rejected"], Interview: ["Shortlist", "Rejected"],
  Shortlist: ["Offer", "Rejected"], Offer: ["Hired", "Rejected"], Hired: [], Rejected: [],
};

function candidateReviewPath(clientId, jobId, applicationId, token) {
  if (!token) throw new Error("Authentication required.");
  if (!validApplicationToken(applicationId)) throw new Error("Invalid application.");
  return applicantPath(clientId, jobId) + "/" + encodeURIComponent(applicationId);
}

export async function getCandidateReview(clientId, jobId, applicationId, token, offset = 0) {
  const path = candidateReviewPath(clientId, jobId, applicationId, token);
  if (!Number.isInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid review offset.");
  const data = await request(path + "/review?offset=" + offset, { token });
  const validPercent = x => typeof x === "number" && Number.isFinite(x) && x >= 0 && x <= 100;
  if (data.application_id !== applicationId || data.job_id !== jobId ||
      !Object.hasOwn(CANDIDATE_TRANSITIONS, data.stage) ||
      !(data.assessment_id === null || validApplicationToken(data.assessment_id)) ||
      (data.assessment_id === null ? data.adjusted_overall_score !== null || data.adjusted_coverage !== null :
        !validPercent(data.adjusted_coverage) || !(data.adjusted_overall_score === null || validPercent(data.adjusted_overall_score)) ||
        (data.adjusted_coverage === 100) !== (data.adjusted_overall_score !== null)) ||
      !Array.isArray(data.overrides) || data.overrides.length > 10 ||
      (data.assessment_id === null && data.overrides.length !== 0) ||
      !data.overrides.every(x => x && typeof x.competency_name === "string" && x.competency_name.trim() &&
        Number.isInteger(x.score) && x.score >= 0 && x.score <= 100 && Number.isSafeInteger(x.event_id) && x.event_id > 0) ||
      new Set(data.overrides.map(x => x.competency_name)).size !== data.overrides.length ||
      !Array.isArray(data.events) || data.events.length > 50 ||
      !data.events.every(x => x && Number.isSafeInteger(x.id) && x.id > 0 && validApplicationToken(x.actor_id) &&
        typeof x.reason === "string" && x.reason.trim() && typeof x.created_at === "string" && Number.isFinite(Date.parse(x.created_at)) &&
        (x.action === "stage" ? x.assessment_id === null && x.competency_name === null &&
          Object.hasOwn(CANDIDATE_TRANSITIONS, x.previous_value) && Object.hasOwn(CANDIDATE_TRANSITIONS, x.updated_value) :
          x.action === "score_override" && validApplicationToken(x.assessment_id) && typeof x.competency_name === "string" && x.competency_name.trim() &&
          (x.previous_value === null || (Number.isInteger(x.previous_value) && x.previous_value >= 0 && x.previous_value <= 100)) &&
          Number.isInteger(x.updated_value) && x.updated_value >= 0 && x.updated_value <= 100)) ||
      typeof data.has_more !== "boolean") throw new Error("Invalid candidate review response.");
  return data;
}

export async function changeCandidateStage(clientId, jobId, applicationId, token, expectedStage, newStage, reason) {
  const path = candidateReviewPath(clientId, jobId, applicationId, token);
  if (!CANDIDATE_TRANSITIONS[expectedStage]?.includes(newStage) || typeof reason !== "string" || !reason.trim() || reason.trim().length > 1000) throw new Error("Select a valid stage and provide a reason.");
  const result = await request(path + "/stage", { token, body: { expected_stage: expectedStage, new_stage: newStage, reason: reason.trim() } });
  if (result.stage !== newStage || !Number.isSafeInteger(result.event_id) || result.event_id < 1) throw new Error("Stage change could not be confirmed. Reload before retrying.");
  return result;
}

export async function overrideCandidateScore(clientId, jobId, applicationId, token, assessmentId, competency, expectedScore, expectedEventId, newScore, reason) {
  const path = candidateReviewPath(clientId, jobId, applicationId, token);
  const validScore = x => Number.isInteger(x) && x >= 0 && x <= 100;
  if (!validApplicationToken(assessmentId) || typeof competency !== "string" || !competency.trim() ||
      !(expectedScore === null || validScore(expectedScore)) ||
      !(expectedEventId === null || (Number.isSafeInteger(expectedEventId) && expectedEventId > 0)) || !validScore(newScore) ||
      typeof reason !== "string" || !reason.trim() || reason.trim().length > 1000) throw new Error("Provide a valid score and reason.");
  const result = await request(path + "/score-override", { token, body: {
    assessment_id: assessmentId, competency_name: competency, expected_score: expectedScore, expected_event_id: expectedEventId,
    new_score: newScore, reason: reason.trim(),
  } });
  if (result.assessment_id !== assessmentId || result.competency_name !== competency || result.score !== newScore || !Number.isSafeInteger(result.event_id) || result.event_id < 1) throw new Error("Score override could not be confirmed. Reload before retrying.");
  return result;
}

// Weights must come from the captured assessment context, not the current job.
export async function generateApplicationAssessment(clientId, jobId, applicationId, token, requestId) {
  if (!token || !validApplicationToken(applicationId) || !validApplicationToken(requestId)) throw new Error("Invalid assessment request.");
  const path = applicantPath(clientId, jobId) + "/" + encodeURIComponent(applicationId) + "/assessment/generate";
  const result = await request(path, { token, body: { request_id: requestId } });
  if (result.assessment?.application_id !== applicationId || result.assessment?.job_id !== jobId ||
      result.assessment?.assessment_id !== requestId) throw new Error("Assessment generation could not be confirmed.");
  return result;
}

function validateAssessmentHistory(result) {
  if (!Array.isArray(result.assessments) || result.assessments.length > 25 || typeof result.has_more !== "boolean" ||
      !result.assessments.every(a => a && validApplicationToken(a.assessment_id) && validApplicationToken(a.generated_by) &&
        typeof a.model_id === "string" && a.model_id.trim() && typeof a.rubric_version === "string" && a.rubric_version.trim() &&
        typeof a.generated_at === "string" && Number.isFinite(Date.parse(a.generated_at)) &&
        typeof a.coverage === "number" && Number.isFinite(a.coverage) && a.coverage >= 0 && a.coverage <= 100 &&
        (a.overall_score === null || typeof a.overall_score === "number" && Number.isFinite(a.overall_score) && a.overall_score >= 0 && a.overall_score <= 100))) throw new Error("Invalid assessment history.");
  return result;
}
export async function getApplicationAssessmentHistory(clientId, jobId, applicationId, token, offset = 0) {
  if (!token || !validApplicationToken(applicationId) || !Number.isInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid assessment request.");
  const path = applicantPath(clientId, jobId) + "/" + encodeURIComponent(applicationId);
  return validateAssessmentHistory(await request(path + "/assessment/history?offset=" + offset, { token }));
}
export async function getApplicationAssessment(clientId, jobId, applicationId, token, assessmentId = null) {
  if (!token) throw new Error("Authentication required.");
  if (!validApplicationToken(applicationId)) throw new Error("Invalid application.");
  const path = applicantPath(clientId, jobId) + "/" + encodeURIComponent(applicationId);
  if (assessmentId !== null && !validApplicationToken(assessmentId)) throw new Error("Invalid assessment.");
  const result = await request(path + "/assessment" + (assessmentId ? "/versions/" + encodeURIComponent(assessmentId) : ""), { token });
  if (!Object.hasOwn(result, "assessment")) throw new Error("Invalid assessment response.");
  const assessment = result.assessment;
  if (assessment === null) return null;
  const context = await request(path + "/assessment-context", { token });
  const entries = assessment?.assessment_result?.competencies;
  const framework = validateCompetencyFramework(context?.competency_framework);
  const validScore = value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 100;
  if (
    (typeof assessment.model_id !== "string" || !assessment.model_id.trim() || assessment.model_id.length > 120) || assessment.application_id !== applicationId || assessment.job_id !== jobId || (assessmentId && assessment.assessment_id !== assessmentId) ||
    context.application_id !== applicationId || context.job_id !== jobId ||
    !Number.isInteger(assessment.competency_revision) ||
    !Number.isInteger(assessment.screening_revision) ||
    context.competency_revision !== assessment.competency_revision ||
    context.screening_revision !== assessment.screening_revision ||
    !validScore(assessment.coverage) ||
    !(assessment.overall_score === null || validScore(assessment.overall_score)) ||
    (assessment.coverage === 100) !== (assessment.overall_score !== null) ||
    !Array.isArray(entries) || entries.length !== framework.competencies.length
  ) throw new Error("Invalid assessment data.");
  const names = new Set();
  for (const item of entries) {
    if (!item || typeof item.competency_name !== "string" || names.has(item.competency_name) ||
        !framework.competencies.some(c => c.name === item.competency_name) ||
        !(item.score === null || (Number.isInteger(item.score) && validScore(item.score))) ||
        typeof item.rationale !== "string" || !item.rationale.trim() ||
        !Array.isArray(item.evidence) || !Array.isArray(item.missing_evidence) ||
        !item.missing_evidence.every(x => typeof x === "string" && x.trim()) ||
        !item.evidence.every(e => e && ["cv", "screening"].includes(e.source) &&
          typeof e.quote === "string" && e.quote.trim() &&
          (e.source === "cv" ? e.question_id === null : Number.isInteger(e.question_id) && e.question_id > 0)) ||
        (item.score !== null && item.evidence.length === 0) ||
        (item.score === null && item.missing_evidence.length === 0)) {
      throw new Error("Invalid assessment data.");
    }
    names.add(item.competency_name);
  }
  // Older/malformed responses must never be supplemented with the current
  // job questionnaire. The assessment context is bound to the captured
  // screening revision above; omit question text if it cannot be validated.
  let screeningQuestions = null;
  try {
    const captured = prepareScreeningQuestionnaire(context.screening_questionnaire).questions;
    if (captured.every(q => framework.competencies.some(c => c.name === q.competency_name))) screeningQuestions = captured;
  } catch { /* Citation numbers remain usable; question text is unavailable. */ }
  return { assessment, framework, screeningQuestions };
}

export async function downloadApplicationCV(
  clientId,
  jobId,
  applicationId,
  token
) {
  if (!token) {
    throw new Error("Authentication required.");
  }

  if (!validApplicationToken(applicationId)) {
    throw new Error("Invalid application.");
  }

  return request(
    applicantPath(clientId, jobId) +
      "/" +
      encodeURIComponent(applicationId) +
      "/cv",
    {
      token,
      responseType: "pdf",
    }
  );
}

export const HUNT_TRANSITIONS = {
  Hunted: ["Under Review", "Rejected"], "Under Review": ["Interview", "Rejected"],
  Interview: ["Shortlist", "Rejected"], Shortlist: ["Offer", "Rejected"],
  Offer: ["Hired", "Rejected"], Hired: [], Rejected: [],
};
const HUNT_URL = /^https:\/\/www\.linkedin\.com\/in\/[a-z0-9][a-z0-9_-]{0,99}\/$/;
function huntPath(clientId, jobId, token) {
  if (!token || !validApplicationToken(clientId) || !validApplicationToken(jobId)) throw new Error("Invalid HUNT request.");
  return `/clients/${encodeURIComponent(clientId)}/jobs/${encodeURIComponent(jobId)}/hunt`;
}
function validHuntSource(x, provider = "serper") {
  return x && typeof x.source_url === "string" && HUNT_URL.test(x.source_url) &&
    x.source_provider === provider && typeof x.source_title === "string" &&
    x.source_title.trim() === x.source_title && x.source_title.length > 0 && Array.from(x.source_title).length <= 200 &&
    !/[\p{Cc}\p{Cf}@]/u.test(x.source_title);
}
function validHuntCandidate(x, jobId) {
  return validHuntSource(x, "recruiter_submitted") && validApplicationToken(x.id) && x.job_id === jobId &&
    Object.hasOwn(HUNT_TRANSITIONS, x.status) && validApplicationToken(x.created_by) &&
    (x.linked_application_id === null || validApplicationToken(x.linked_application_id)) && Number.isSafeInteger(x.link_revision) && x.link_revision >= 0 &&
    typeof x.created_at === "string" && Number.isFinite(Date.parse(x.created_at));
}
export async function searchHunt(clientId, jobId, token, filters) {
  const path = huntPath(clientId, jobId, token);
  const result = await request(path + "/search", { token, body: filters });
  if (!Array.isArray(result.results) || result.results.length > filters.limit || result.requested_limit !== filters.limit ||
      !result.results.every(x => validHuntSource(x)) || new Set(result.results.map(x => x.source_url)).size !== result.results.length) throw new Error("Invalid search response.");
  return result;
}
export async function listHunt(clientId, jobId, token, offset = 0) {
  const path = huntPath(clientId, jobId, token);
  if (!Number.isInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid offset.");
  const result = await request(path + "/candidates?offset=" + offset, { token });
  if (!Array.isArray(result.candidates) || result.candidates.length > 25 || typeof result.has_more !== "boolean" ||
      !result.candidates.every(x => validHuntCandidate(x, jobId))) throw new Error("Invalid candidate response.");
  return result;
}
export async function saveHunt(clientId, jobId, token, source) {
  const path = huntPath(clientId, jobId, token);
  if (!validHuntSource(source)) throw new Error("Invalid profile.");
  const result = await request(path + "/candidates", { token, body: { source_url: source.source_url, source_title: source.source_title } });
  if (typeof result.created !== "boolean" || !validHuntCandidate(result.candidate, jobId) || result.candidate.source_url !== source.source_url) throw new Error("Candidate save could not be confirmed.");
  return result;
}
function huntCandidatePath(clientId, jobId, candidateId, token) {
  if (!validApplicationToken(candidateId)) throw new Error("Invalid candidate.");
  return huntPath(clientId, jobId, token) + "/candidates/" + encodeURIComponent(candidateId);
}
export async function generateHuntAssessment(clientId, jobId, candidateId, token, requestId, evidenceText, attested, notSearchSnippet) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!validApplicationToken(requestId) || typeof evidenceText !== "string" || !evidenceText.trim() || evidenceText.length > 10000 || attested !== true || notSearchSnippet !== true) throw new Error("Provide and attest the independent evidence.");
  const result = await request(path + "/assessment", { token, body: { request_id: requestId, evidence_text: evidenceText, evidence_attested: true, not_search_snippet: true } });
  if (result.assessment?.assessment_id !== requestId || result.assessment?.candidate_id !== candidateId || result.assessment?.job_id !== jobId) throw new Error("Assessment generation could not be confirmed.");
  return result;
}
export async function getHuntAssessmentHistory(clientId, jobId, candidateId, token, offset = 0) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!Number.isInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid offset.");
  return validateAssessmentHistory(await request(path + "/assessment/history?offset=" + offset, { token }));
}
export async function getHuntAssessment(clientId, jobId, candidateId, token, offset = 0, assessmentId = null) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!Number.isInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid offset.");
  if (assessmentId !== null && !validApplicationToken(assessmentId)) throw new Error("Invalid assessment.");
  const result = await request(path + "/assessment?offset=" + offset + (assessmentId ? "&assessment_id=" + encodeURIComponent(assessmentId) : ""), { token });
  const assessment = result.assessment;
  const validScore = value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 100;
  if (!Object.hasOwn(result, "assessment") || !Array.isArray(result.overrides) || !Array.isArray(result.events) || result.events.length > 50 || typeof result.has_more !== "boolean" || typeof result.is_latest !== "boolean") throw new Error("Invalid HUNT assessment response.");
  if (assessment === null) {
    if (result.overrides.length || result.is_latest || result.adjusted_overall_score !== null || result.adjusted_coverage !== null) throw new Error("Invalid HUNT assessment response.");
    return result;
  }
  const framework = validateCompetencyFramework(assessment.competency_framework);
  const entries = assessment.assessment_result?.competencies;
  if (!validApplicationToken(assessment.assessment_id) || (assessmentId && assessment.assessment_id !== assessmentId) || assessment.candidate_id !== candidateId || assessment.job_id !== jobId ||
      !Number.isInteger(assessment.competency_revision) || assessment.competency_revision < 0 ||
      !Number.isInteger(assessment.version) || assessment.version < 1 || !validApplicationToken(assessment.generated_by) ||
      typeof assessment.generated_at !== "string" || !Number.isFinite(Date.parse(assessment.generated_at)) ||
      typeof assessment.model_id !== "string" || !assessment.model_id.trim() || assessment.model_id.length > 120 || typeof assessment.rubric_version !== "string" || !assessment.rubric_version.trim() ||
      assessment.evidence_source !== "recruiter_submitted_unverified" || typeof assessment.evidence_text !== "string" || !assessment.evidence_text.trim() || assessment.evidence_text.length > 10000 ||
      !validScore(assessment.coverage) || !(assessment.overall_score === null || validScore(assessment.overall_score)) ||
      (assessment.coverage === 100) !== (assessment.overall_score !== null) ||
      !Array.isArray(entries) || entries.length !== framework.competencies.length ||
      !validScore(result.adjusted_coverage) || !(result.adjusted_overall_score === null || validScore(result.adjusted_overall_score)) ||
      (result.adjusted_coverage === 100) !== (result.adjusted_overall_score !== null)) throw new Error("Invalid HUNT assessment data.");
  const names = new Set();
  for (const item of entries) {
    if (!item || typeof item.competency_name !== "string" || names.has(item.competency_name) || !framework.competencies.some(c => c.name === item.competency_name) ||
        !(item.score === null || Number.isInteger(item.score) && validScore(item.score)) || typeof item.rationale !== "string" || !item.rationale.trim() ||
        !Array.isArray(item.evidence) || !Array.isArray(item.missing_evidence) || !item.missing_evidence.every(x => typeof x === "string" && x.trim()) ||
        !item.evidence.every(e => e && e.source === "recruiter_submitted_unverified" && e.question_id === null && typeof e.quote === "string" && e.quote.trim() && assessment.evidence_text.includes(e.quote)) ||
        (item.score !== null && item.evidence.length === 0) || (item.score === null && item.missing_evidence.length === 0)) throw new Error("Invalid HUNT assessment data.");
    names.add(item.competency_name);
  }
  if (result.overrides.length > entries.length || !result.overrides.every(o => o && names.has(o.competency_name) && Number.isInteger(o.score) && validScore(o.score) && Number.isSafeInteger(o.event_id) && o.event_id > 0) ||
      new Set(result.overrides.map(o => o.competency_name)).size !== result.overrides.length ||
      !result.events.every(e => e && Number.isSafeInteger(e.id) && e.id > 0 && validApplicationToken(e.assessment_id) && validApplicationToken(e.actor_id) &&
        typeof e.competency_name === "string" && e.competency_name.trim() && (e.previous_value === null || Number.isInteger(e.previous_value) && validScore(e.previous_value)) &&
        Number.isInteger(e.updated_value) && validScore(e.updated_value) && typeof e.reason === "string" && e.reason.trim() &&
        typeof e.created_at === "string" && Number.isFinite(Date.parse(e.created_at)))) throw new Error("Invalid HUNT assessment overrides.");
  return { ...result, framework };
}
export async function overrideHuntScore(clientId, jobId, candidateId, token, assessmentId, competency, expectedScore, expectedEventId, newScore, reason) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!validApplicationToken(assessmentId) || typeof competency !== "string" || !competency.trim() ||
      !(expectedScore === null || Number.isInteger(expectedScore) && expectedScore >= 0 && expectedScore <= 100) ||
      !(expectedEventId === null || Number.isSafeInteger(expectedEventId) && expectedEventId > 0) ||
      !Number.isInteger(newScore) || newScore < 0 || newScore > 100 || typeof reason !== "string" || !reason.trim() || reason.trim().length > 1000) throw new Error("Provide a valid score and reason.");
  const result = await request(path + "/score-override", { token, body: { assessment_id: assessmentId, competency_name: competency, expected_score: expectedScore, expected_event_id: expectedEventId, new_score: newScore, reason: reason.trim() } });
  if (result.assessment_id !== assessmentId || result.competency_name !== competency || result.score !== newScore || !Number.isSafeInteger(result.event_id) || result.event_id < 1) throw new Error("Score override could not be confirmed.");
  return result;
}
export async function changeHuntStage(clientId, jobId, candidateId, token, expected, next, reason) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!HUNT_TRANSITIONS[expected]?.includes(next) || typeof reason !== "string" || !reason.trim() || reason.trim().length > 1000) throw new Error("Select a valid stage and provide a reason.");
  const result = await request(path + "/stage", { token, body: { expected_stage: expected, new_stage: next, reason: reason.trim() } });
  if (result.stage !== next || !Number.isSafeInteger(result.event_id) || result.event_id < 1) throw new Error("Stage change could not be confirmed.");
  return result;
}
export async function linkHuntApplication(clientId, jobId, candidateId, token, expected, expectedRevision, applicationId, reason, confirmedSamePerson) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!(expected === null || validApplicationToken(expected)) || !Number.isSafeInteger(expectedRevision) || expectedRevision < 0 || !(applicationId === null || validApplicationToken(applicationId)) ||
      typeof confirmedSamePerson !== "boolean" || (applicationId !== null && !confirmedSamePerson) ||
      typeof reason !== "string" || !reason.trim() || reason.trim().length > 1000) throw new Error("Choose an application, confirm the identity and provide a reason.");
  const result = await request(path + "/application", { token, body: { expected_application_id: expected, expected_link_revision: expectedRevision, application_id: applicationId, reason: reason.trim(), confirmed_same_person: confirmedSamePerson } });
  if (result.linked_application_id !== applicationId || result.link_revision !== expectedRevision + 1 || !Number.isSafeInteger(result.link_revision) || !Number.isSafeInteger(result.event_id) || result.event_id < 1) throw new Error("Application link could not be confirmed.");
  return result;
}
export async function getHuntHistory(clientId, jobId, candidateId, token, offset = 0) {
  const path = huntCandidatePath(clientId, jobId, candidateId, token);
  if (!Number.isInteger(offset) || offset < 0 || offset > 1000000) throw new Error("Invalid offset.");
  const result = await request(path + "/history?offset=" + offset, { token });
  if (!Array.isArray(result.events) || result.events.length > 50 || typeof result.has_more !== "boolean" ||
      !result.events.every(e => e && Number.isSafeInteger(e.id) && e.id > 0 && ["stage", "link_application"].includes(e.action) &&
        (e.previous_value === null || typeof e.previous_value === "string") && (e.updated_value === null || typeof e.updated_value === "string") &&
        typeof e.reason === "string" && e.reason.trim() && validApplicationToken(e.actor_id) && Number.isFinite(Date.parse(e.created_at)))) throw new Error("Invalid history response.");
  return result;
}

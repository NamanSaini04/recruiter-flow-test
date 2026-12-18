// Node's built-in test runner. No network, browser or actual user credentials.
import assert from "node:assert/strict";
import { afterEach, test, mock } from "node:test";

const previousEnv = {
  NEXT_PUBLIC_INVITE_ONLY: process.env.NEXT_PUBLIC_INVITE_ONLY,
  NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL,
};
let moduleId = 0;

async function api({ staging = true, base } = {}) {
  process.env.NEXT_PUBLIC_INVITE_ONLY = String(staging);
  if (base === undefined) delete process.env.NEXT_PUBLIC_API_URL;
  else process.env.NEXT_PUBLIC_API_URL = base;
  return import(`../components/api.js?test=${++moduleId}`);
}

afterEach(() => {
  mock.restoreAll();
  for (const [key, value] of Object.entries(previousEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

function fakeFetch(response) {
  return mock.method(globalThis, "fetch", async () => response);
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

test("GET uses same-origin endpoint, Bearer token and no request body", async () => {
  const { request } = await api();
  const fetch = fakeFetch(json([{ id: "test-id", name: "Test Client" }]));
  assert.deepEqual(await request("/clients", { token: "fake-token" }), [{ id: "test-id", name: "Test Client" }]);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.equal(url, "/clients");
  assert.equal(options.method, "GET");
  assert.equal(options.cache, "no-store");
  assert.equal(options.headers.Authorization, "Bearer fake-token");
  assert.equal(Object.hasOwn(options, "body"), false);
});

test("POST serializes request body and returns inserted record", async () => {
  const { request } = await api();
  const expected = {
  title: "Data Analyst",
  location: "Dubai",
  job_description: "Analyse business data.",
  hiring_manager_notes: "Strong SQL skills preferred.",
  department: "Analytics",
  hiring_manager_name: "Alex Smith",
  hiring_manager_email: "alex@example.com",
  seniority_tier: "Mid-Senior",
  salary_min: "10000",
  salary_max: "20000",
  salary_currency: "AED",
  salary_period: "monthly",
  employment_type: "Full-time",
  notice_period_days: "30",
  target_start_date: "2027-01-15",
  number_of_openings: "3"
};
  const fetch = fakeFetch(json({ id: "test-job", ...expected }, 201));
  const result = await request("/clients/test-client/jobs", { token: "fake-token", body: expected });
  assert.equal(result.id, "test-job");
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.equal(url, "/clients/test-client/jobs");
  assert.equal(options.method, "POST");
  assert.equal(options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(options.body), expected);
});

test("uses configured separate backend in non-staging mode", async () => {
  const { request } = await api({ staging: false, base: "https://backend.example.test" });
  const fetch = fakeFetch(json([]));
  assert.deepEqual(await request("/clients"), []);
  assert.equal(fetch.mock.calls[0].arguments[0], "https://backend.example.test/clients");
});

test("uses localhost fallback in local mode", async () => {
  const { request } = await api({ staging: false });
  const fetch = fakeFetch(json([]));
  await request("/clients");
  assert.equal(fetch.mock.calls[0].arguments[0], "http://localhost:8000/clients");
});

test("HTTP 409 surfaces detail and preserves status", async () => {
  const { request } = await api();
  fakeFetch(json({ detail: "Duplicate client." }, 409));
  await assert.rejects(() => request("/clients", { body: { name: "Test" } }),
    (error) => error.status === 409 && error.message === "Duplicate client.");
});

test("HTTP 401 retains status for session expiration handling", async () => {
  const { request } = await api();
  fakeFetch(json({ detail: "Sign in first." }, 401));
  await assert.rejects(() => request("/clients"), (error) => error.status === 401);
});

test("network failure returns actionable feedback", async () => {
  const { request } = await api();
  mock.method(globalThis, "fetch", async () => { throw new Error("simulated offline"); });
  await assert.rejects(() => request("/clients"), /Could not reach the workspace/);
});

test("non-JSON error response provides a generic message and status", async () => {
  const { request } = await api();
  fakeFetch(new Response("<h1>Unavailable</h1>", { status: 503 }));
  await assert.rejects(() => request("/clients"),
    (error) => error.status === 503 && /could not be completed/.test(error.message));
});

test("invalid JSON on a success response must not look like a valid record", async () => {
  const { request } = await api();
  fakeFetch(new Response("<html>Not JSON</html>", { status: 200 }));
  await assert.rejects(() => request("/clients"), /unexpected response/);
});

test("JSON null on a successful response must not look like a valid record", async () => {
  const { request } = await api();
  fakeFetch(json(null));
  await assert.rejects(() => request("/clients"), /unexpected response/);
});

test("PATCH updates an existing requisition", async () => {
  const { request } = await api();

  const changes = {
    title: "Lead AI Engineer",
    salary_max: 25000,
  };

  const fetch = fakeFetch(
    json({ id: "test-job", ...changes })
  );

  const result = await request(
    "/clients/test-client/jobs/test-job",
    {
      token: "fake-token",
      body: changes,
      method: "PATCH",
    }
  );

  const [url, options] = fetch.mock.calls[0].arguments;

  assert.equal(url, "/clients/test-client/jobs/test-job");
  assert.equal(options.method, "PATCH");
  assert.equal(options.headers.Authorization, "Bearer fake-token");
  assert.deepEqual(JSON.parse(options.body), changes);
  assert.equal(result.title, "Lead AI Engineer");
});

test("uploads a JD using multipart form data", async () => {
  const { request } = await api();

  const fetch = fakeFetch(
    json({ text: "Python experience required." })
  );

  const formData = new FormData();

  formData.append(
    "file",
    new Blob(["test document"]),
    "job.docx"
  );

  const result = await request(
    "/clients/test-client/jd-text",
    {
      token: "fake-token",
      method: "POST",
      formData,
    }
  );

  const [url, options] = fetch.mock.calls[0].arguments;

  assert.equal(url, "/clients/test-client/jd-text");
  assert.equal(options.method, "POST");
  assert.equal(options.body, formData);
  assert.equal(options.headers.Authorization, "Bearer fake-token");
  assert.equal(Object.hasOwn(options.headers, "Content-Type"), false);
  assert.equal(result.text, "Python experience required.");
});

test("rejects oversized JD upload", async () => {
  const { request } = await api();

  fakeFetch(
    json({ detail: "File must not exceed 5 MB." }, 413)
  );

  await assert.rejects(
    () => request("/clients/test-client/jd-text", {
      token: "fake-token",
      method: "POST",
      formData: new FormData(),
    }),
    (error) => error.status === 413
  );
});

test("AI extracts structured JD requirements", async () => {
  const { extractJDRequirements } = await api();

  const expected = {
    must_have: ["Python", "SQL"],
    nice_to_have: ["AWS"],
    years_of_experience: ["3 years"],
    industries: ["Technology"],
    certifications: [],
    languages: ["English"],
  };

  const fetch = fakeFetch(json(expected));

  const result = await extractJDRequirements(
    "test-client",
    "Python and SQL required.",
    "fake-token"
  );

  assert.deepEqual(result, expected);

  const [url, options] = fetch.mock.calls[0].arguments;

  assert.equal(url, "/clients/test-client/jd-requirements");
  assert.equal(options.method, "POST");
  assert.equal(options.headers.Authorization, "Bearer fake-token");

  assert.deepEqual(JSON.parse(options.body), {
    job_description: "Python and SQL required.",
  });
});


test("AI extraction rejects malformed requirements", async () => {
  const { extractJDRequirements } = await api();

  fakeFetch(json({
    must_have: "Python",
  }));

  await assert.rejects(
    () => extractJDRequirements(
      "test-client",
      "Python required.",
      "fake-token"
    ),
    /invalid job requirements/
  );
});


test("AI extraction preserves provider error status", async () => {
  const { extractJDRequirements } = await api();

  fakeFetch(json({
    detail: "AI extraction unavailable.",
  }, 503));

  await assert.rejects(
    () => extractJDRequirements(
      "test-client",
      "Python required.",
      "fake-token"
    ),
    (error) => error.status === 503
  );
});

function requirementForm(fields, values = {}) {
  return Object.fromEntries(
    fields.map((field) => [
      "requirement_" + field,
      values[field] ?? "",
    ])
  );
}


test("Requirement form converts lines into structured JSON", async () => {
  const {
    prepareJDRequirements,
    JD_REQUIREMENT_FIELDS,
  } = await api();

  const result = prepareJDRequirements({
    title: "AI Engineer",
    ...requirementForm(JD_REQUIREMENT_FIELDS, {
      must_have: " Python \nSQL\n\n",
      nice_to_have: "AWS",
    }),
  });

  assert.equal(result.title, "AI Engineer");

  assert.deepEqual(result.jd_requirements, {
    must_have: ["Python", "SQL"],
    nice_to_have: ["AWS"],
    years_of_experience: [],
    industries: [],
    certifications: [],
    languages: [],
  });

  assert.equal(
    Object.hasOwn(result, "requirement_must_have"),
    false
  );
});


test("Empty requirements are omitted", async () => {
  const {
    prepareJDRequirements,
    JD_REQUIREMENT_FIELDS,
  } = await api();

  const result = prepareJDRequirements({
    title: "AI Engineer",
    ...requirementForm(JD_REQUIREMENT_FIELDS),
  });

  assert.deepEqual(result, {
    title: "AI Engineer",
  });
});


test("Unchanged requirements are not resubmitted", async () => {
  const {
    prepareJDRequirements,
    JD_REQUIREMENT_FIELDS,
  } = await api();

  const original = {
    must_have: ["Python"],
    nice_to_have: [],
    years_of_experience: [],
    industries: [],
    certifications: [],
    languages: [],
  };

  const result = prepareJDRequirements(
    {
      title: "Senior AI Engineer",
      ...requirementForm(JD_REQUIREMENT_FIELDS, {
        must_have: "Python",
      }),
    },
    original
  );

  assert.deepEqual(result, {
    title: "Senior AI Engineer",
  });
});


test("Clearing saved requirements sends null", async () => {
  const {
    prepareJDRequirements,
    JD_REQUIREMENT_FIELDS,
  } = await api();

  const original = {
    must_have: ["Python"],
    nice_to_have: [],
    years_of_experience: [],
    industries: [],
    certifications: [],
    languages: [],
  };

  const result = prepareJDRequirements(
    requirementForm(JD_REQUIREMENT_FIELDS),
    original
  );

  assert.deepEqual(result, {
    jd_requirements: null,
  });
});


test("Oversized requirement entries are rejected", async () => {
  const {
    prepareJDRequirements,
    JD_REQUIREMENT_FIELDS,
  } = await api();

  assert.throws(
    () => prepareJDRequirements(
      requirementForm(JD_REQUIREMENT_FIELDS, {
        must_have: "x".repeat(301),
      })
    ),
    /300 characters/
  );
});


test("Excessive requirement counts are rejected", async () => {
  const {
    prepareJDRequirements,
    JD_REQUIREMENT_FIELDS,
  } = await api();

  assert.throws(
    () => prepareJDRequirements(
      requirementForm(JD_REQUIREMENT_FIELDS, {
        must_have: Array(31).fill("Python").join("\n"),
      })
    ),
    /30 requirements/
  );
});
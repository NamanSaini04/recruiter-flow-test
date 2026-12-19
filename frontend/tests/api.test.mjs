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

function sampleScreeningQuestionnaire() {
  return {
    questions: [
      {
        competency_name: "Python",
        question: "Describe a Python project.",
        evaluation_guidance:
          "Look for practical programming evidence.",
      },
      {
        competency_name: "SQL",
        question: "Describe your SQL experience.",
        evaluation_guidance:
          "Look for database querying evidence.",
      },
    ],
  };
}


function savedScreeningRecord(overrides = {}) {
  return {
    id: "job-id",
    client_id: "client-id",
    owner_id: "owner-id",
    status: "Draft",
    competency_revision: 3,
    competency_approved_at: "2026-12-19T10:00:00Z",
    competency_approved_by: "owner-id",
    screening_questionnaire:
      sampleScreeningQuestionnaire(),
    screening_competency_revision: 3,
    screening_revision: 1,
    screening_approved_at: null,
    screening_approved_by: null,
    ...overrides,
  };
}


test("screening preparation trims values without mutation", async () => {
  const { prepareScreeningQuestionnaire } = await api();

  const source = sampleScreeningQuestionnaire();

  source.questions[0].question =
    "  Describe a Python project.  ";

  const result = prepareScreeningQuestionnaire(source);

  assert.equal(
    result.questions[0].question,
    "Describe a Python project."
  );

  assert.equal(
    source.questions[0].question,
    "  Describe a Python project.  "
  );
});


const invalidScreeningQuestionnaires = [
  null,

  [],

  { questions: [] },

  {
    questions: Array.from(
      { length: 21 },
      (_, i) => ({
        competency_name: "Python",
        question: `Question ${i}`,
        evaluation_guidance: "Check practical skills.",
      })
    ),
  },

  {
    ...sampleScreeningQuestionnaire(),
    approved: true,
  },

  {
    questions: [
      {
        competency_name: "Python",
        question: 123,
        evaluation_guidance: "Check skills.",
      },
    ],
  },

  {
    questions: [
      {
        competency_name: "Python",
        question: " ",
        evaluation_guidance: "Check skills.",
      },
    ],
  },

  {
    questions: [
      {
        competency_name: "Python",
        question: "x".repeat(501),
        evaluation_guidance: "Check skills.",
      },
    ],
  },

  {
    questions: [
      {
        competency_name: "Python",
        question: "Describe your experience.",
        evaluation_guidance: "Check skills.",
      },
      {
        competency_name: "SQL",
        question: "DESCRIBE  YOUR EXPERIENCE.",
        evaluation_guidance: "Check skills.",
      },
    ],
  },
];


for (
  const [index, value]
  of invalidScreeningQuestionnaires.entries()
) {
  test(`invalid screening questionnaire ${index} rejected`, async () => {
    const { prepareScreeningQuestionnaire } = await api();

    assert.throws(
      () => prepareScreeningQuestionnaire(value)
    );
  });
}


test("screening generation sends correct request", async () => {
  const { generateScreeningQuestionnaire } = await api();

  const expected = {
    competency_revision: 3,
    questionnaire: sampleScreeningQuestionnaire(),
  };

  const fetch = fakeFetch(json(expected));

  const result = await generateScreeningQuestionnaire(
    "client-id",
    "job-id",
    3,
    "test-token"
  );

  assert.deepEqual(result, expected);

  const [url, options] =
    fetch.mock.calls[0].arguments;

  assert.equal(
    url,
    "/clients/client-id/jobs/job-id/screening-questionnaire/generate"
  );

  assert.equal(options.method, "POST");

  assert.equal(
    options.headers.Authorization,
    "Bearer test-token"
  );

  assert.deepEqual(
    JSON.parse(options.body),
    { expected_revision: 3 }
  );
});


const invalidGenerationResponses = [
  null,

  {
    competency_revision: 4,
    questionnaire: sampleScreeningQuestionnaire(),
  },

  {
    competency_revision: 3,
    questionnaire: { questions: [] },
  },
];


for (
  const [index, value]
  of invalidGenerationResponses.entries()
) {
  test(`invalid screening generation response ${index}`, async () => {
    const { generateScreeningQuestionnaire } = await api();

    fakeFetch(json(value));

    await assert.rejects(
      () => generateScreeningQuestionnaire(
        "client-id",
        "job-id",
        3,
        "test-token"
      )
    );
  });
}


for (const revision of [-1, 1.5, true, 2147483648]) {
  test(`invalid screening revision ${revision} rejected`, async () => {
    const {
      generateScreeningQuestionnaire,
      saveScreeningQuestionnaire,
    } = await api();

    const fetch = fakeFetch(
      json(savedScreeningRecord())
    );

    await assert.rejects(
      () => generateScreeningQuestionnaire(
        "client-id",
        "job-id",
        revision,
        "test-token"
      )
    );

    await assert.rejects(
      () => saveScreeningQuestionnaire(
        "client-id",
        "job-id",
        3,
        revision,
        sampleScreeningQuestionnaire(),
        "test-token"
      )
    );

    assert.equal(fetch.mock.callCount(), 0);
  });
}


test("screening requires requisition and token", async () => {
  const {
    generateScreeningQuestionnaire,
    saveScreeningQuestionnaire,
  } = await api();

  const fetch = fakeFetch(
    json(savedScreeningRecord())
  );

  await assert.rejects(
    () => generateScreeningQuestionnaire(
      "",
      "job-id",
      3,
      "test-token"
    )
  );

  await assert.rejects(
    () => saveScreeningQuestionnaire(
      "client-id",
      "job-id",
      3,
      0,
      sampleScreeningQuestionnaire(),
      ""
    )
  );

  assert.equal(fetch.mock.callCount(), 0);
});


test("screening save sends both revisions and questionnaire", async () => {
  const { saveScreeningQuestionnaire } = await api();

  const expected = savedScreeningRecord();

  const fetch = fakeFetch(json(expected));

  const questionnaire = sampleScreeningQuestionnaire();

  const result = await saveScreeningQuestionnaire(
    "client-id",
    "job-id",
    3,
    0,
    questionnaire,
    "test-token"
  );

  assert.deepEqual(result, expected);

  const [url, options] =
    fetch.mock.calls[0].arguments;

  assert.equal(
    url,
    "/clients/client-id/jobs/job-id/screening-questionnaire/save"
  );

  assert.equal(options.method, "POST");

  assert.equal(
    options.headers.Authorization,
    "Bearer test-token"
  );

  assert.deepEqual(
    JSON.parse(options.body),
    {
      expected_competency_revision: 3,
      expected_screening_revision: 0,
      questionnaire,
    }
  );
});


test("screening unchanged save accepts same revision", async () => {
  const { saveScreeningQuestionnaire } = await api();

  fakeFetch(json(savedScreeningRecord()));

  const result = await saveScreeningQuestionnaire(
    "client-id",
    "job-id",
    3,
    1,
    sampleScreeningQuestionnaire(),
    "test-token"
  );

  assert.equal(result.screening_revision, 1);
});


const invalidScreeningSaveResponses = [
  savedScreeningRecord({ id: "wrong-job" }),

  savedScreeningRecord({ client_id: "wrong-client" }),

  savedScreeningRecord({
    screening_competency_revision: 2,
  }),

  savedScreeningRecord({
    screening_revision: 99,
  }),

  savedScreeningRecord({
    screening_questionnaire: null,
  }),

  savedScreeningRecord({
    competency_approved_by: "wrong-owner",
  }),

  savedScreeningRecord({
    screening_approved_at: "2026-12-19T10:00:00Z",
    screening_approved_by: "owner-id",
  }),
];


for (
  const [index, value]
  of invalidScreeningSaveResponses.entries()
) {
  test(`invalid screening save response ${index}`, async () => {
    const { saveScreeningQuestionnaire } = await api();

    fakeFetch(json(value));

    await assert.rejects(
      () => saveScreeningQuestionnaire(
        "client-id",
        "job-id",
        3,
        0,
        sampleScreeningQuestionnaire(),
        "test-token"
      )
    );
  });
}


for (const status of [401, 404, 409, 422, 503]) {
  test(`screening preserves HTTP ${status}`, async () => {
    const { saveScreeningQuestionnaire } = await api();

    fakeFetch(
      json(
        { detail: "Screening request failed." },
        status
      )
    );

    await assert.rejects(
      () => saveScreeningQuestionnaire(
        "client-id",
        "job-id",
        3,
        0,
        sampleScreeningQuestionnaire(),
        "test-token"
      ),
      (error) =>
        error.status === status &&
        error.message === "Screening request failed."
    );
  });
}


function screeningTransitionRecord(status) {
  return {
    id: "job-id",
    client_id: "client-id",
    owner_id: "owner-id",
    status,
    competency_revision: 1,
    screening_competency_revision: 1,
    screening_revision: 2,
    competency_approved_at: "2026-12-20T00:00:00Z",
    competency_approved_by: "owner-id",
    screening_approved_at: "2026-12-20T00:10:00Z",
    screening_approved_by: "owner-id",
    competency_framework: {
      competencies: [
        {
          name: "Python",
          description: "Analyse business data",
          weight: 100,
        },
      ],
    },
    screening_questionnaire: {
      questions: [
        {
          competency_name: "Python",
          question: "Describe a Python analytics project.",
          evaluation_guidance:
            "Look for relevant practical experience.",
        },
      ],
    },
  };
}

const screeningTransitionCases = [
  [
    "approveScreeningQuestionnaire",
    "/screening-questionnaire/approve",
    "Draft",
  ],
  [
    "activateRequisition",
    "/activate",
    "Active",
  ],
];

for (const [name, suffix, status] of screeningTransitionCases) {
  test(`${name} sends correct request`, async () => {
    const module = await api();

    const record = screeningTransitionRecord(status);

    const fetchMock = fakeFetch(json(record));

    const result = await module[name](
      "client-id",
      "job-id",
      1,
      2,
      "test-token"
    );

    assert.deepEqual(result, record);

    const [url, options] =
      fetchMock.mock.calls[0].arguments;

    assert.equal(
      url,
      "/clients/client-id/jobs/job-id" + suffix
    );

    assert.equal(options.method, "POST");

    assert.equal(
      options.headers.Authorization,
      "Bearer test-token"
    );

    assert.deepEqual(
      JSON.parse(options.body),
      {
        expected_competency_revision: 1,
        expected_screening_revision: 2,
      }
    );
  });

  for (const invalid of [-1, true, "2", 0]) {
    test(`${name} rejects revision ${JSON.stringify(invalid)}`, async () => {
      const module = await api();

      const fetchMock = fakeFetch(
        json(screeningTransitionRecord(status))
      );

      await assert.rejects(
        () => module[name](
          "client-id",
          "job-id",
          1,
          invalid,
          "test-token"
        )
      );

      assert.equal(fetchMock.mock.callCount(), 0);
    });
  }

  for (const code of [401, 404, 409, 422, 503]) {
    test(`${name} preserves HTTP ${code}`, async () => {
      const module = await api();

      fakeFetch(
        json({ detail: "Transition failed." }, code)
      );

      await assert.rejects(
        () => module[name](
          "client-id",
          "job-id",
          1,
          2,
          "test-token"
        ),
        (error) =>
          error.status === code &&
          error.message === "Transition failed."
      );
    });
  }
}

const invalidActivationMetadata = [
  { status: "Draft" },
  { id: "wrong-job" },
  { screening_revision: 99 },
  { screening_competency_revision: 99 },
  { screening_approved_at: "invalid-date" },
  { screening_approved_by: "wrong-owner" },
  { screening_questionnaire: null },
];

for (const [index, invalid] of invalidActivationMetadata.entries()) {
  test(`activation rejects invalid metadata ${index}`, async () => {
    const module = await api();

    fakeFetch(
      json({
        ...screeningTransitionRecord("Active"),
        ...invalid,
      })
    );

    await assert.rejects(
      () => module.activateRequisition(
        "client-id",
        "job-id",
        1,
        2,
        "test-token"
      )
    );
  });
}

const applicationLinkTestToken =
  "11111111-1111-4111-8111-111111111111";

const applicationLinkTestRecord = {
  token: applicationLinkTestToken,
  issued_at: "2026-12-20T00:00:00+00:00",
};

const publicApplicationTestRecord = {
  title: "Data Analyst",
  location: "Dubai",
  department: "Analytics",
  employment_type: "Full-time",
  job_description: "Analyse business data.",
  questions: [
    {
      question_id: 1,
      question: "Describe your Python experience.",
    },
    {
      question_id: 2,
      question: "Describe your SQL experience.",
    },
  ],
};

for (const [name, method, suffix, result] of [
  [
    "getApplicationLink",
    "GET",
    "",
    applicationLinkTestRecord,
  ],
  [
    "issueApplicationLink",
    "POST",
    "",
    applicationLinkTestRecord,
  ],
  [
    "revokeApplicationLink",
    "POST",
    "/revoke",
    { revoked: true },
  ],
]) {
  test(`${name} sends correct request`, async () => {
    const module = await api();

    fakeFetch(json(result));

    const response = await module[name](
      "client-id",
      "job-id",
      "test-token"
    );

    assert.deepEqual(response, result);

    const [url, options] =
      globalThis.fetch.mock.calls[0].arguments;

    assert.ok(
      String(url).endsWith(
        "/clients/client-id/jobs/job-id/application-link" +
          suffix
      )
    );

    assert.equal(options.method, method);

    assert.equal(
      new Headers(options.headers).get("Authorization"),
      "Bearer test-token"
    );
  });
}

test("getApplicationLink accepts no saved link", async () => {
  const module = await api();

  const record = {
    token: null,
    issued_at: null,
  };

  fakeFetch(json(record));

  assert.deepEqual(
    await module.getApplicationLink(
      "client-id",
      "job-id",
      "test-token"
    ),
    record
  );
});

for (const record of [
  { token: "invalid", issued_at: null },
  { token: null, issued_at: null },
  {
    token: applicationLinkTestToken,
    issued_at: "invalid-date",
  },
]) {
  test("issueApplicationLink rejects invalid metadata", async () => {
    const module = await api();

    fakeFetch(json(record));

    await assert.rejects(() =>
      module.issueApplicationLink(
        "client-id",
        "job-id",
        "test-token"
      )
    );
  });
}

test("getPublicRequisition requires no recruiter token", async () => {
  const module = await api();

  fakeFetch(json(publicApplicationTestRecord));

  const result = await module.getPublicRequisition(
    applicationLinkTestToken
  );

  assert.deepEqual(
    result,
    publicApplicationTestRecord
  );

  const [url, options] =
    globalThis.fetch.mock.calls[0].arguments;

  assert.ok(
    String(url).endsWith(
      "/public/requisitions/" +
        applicationLinkTestToken
    )
  );

  assert.equal(
    new Headers(options.headers).has("Authorization"),
    false
  );
});

test("getPublicRequisition rejects invalid token", async () => {
  const module = await api();

  await assert.rejects(() =>
    module.getPublicRequisition("invalid-token")
  );
});

for (const field of [
  "owner_id",
  "hiring_manager_email",
  "hiring_manager_notes",
  "competency_framework",
]) {
  test(`public requisition rejects ${field}`, async () => {
    const module = await api();

    fakeFetch(
      json({
        ...publicApplicationTestRecord,
        [field]: "Private information",
      })
    );

    await assert.rejects(() =>
      module.getPublicRequisition(
        applicationLinkTestToken
      )
    );
  });
}

test("public requisition rejects evaluation guidance", async () => {
  const module = await api();

  fakeFetch(
    json({
      ...publicApplicationTestRecord,
      questions: [
        {
          question_id: 1,
          question: "Describe your experience.",
          evaluation_guidance: "Recruiter-only information.",
        },
      ],
    })
  );

  await assert.rejects(() =>
    module.getPublicRequisition(
      applicationLinkTestToken
    )
  );
});

test("public requisition rejects invalid question identifiers", async () => {
  const module = await api();

  fakeFetch(
    json({
      ...publicApplicationTestRecord,
      questions: [
        {
          question_id: 2,
          question: "Describe your experience.",
        },
      ],
    })
  );

  await assert.rejects(() =>
    module.getPublicRequisition(
      applicationLinkTestToken
    )
  );
});

test("public requisition preserves HTTP 404", async () => {
  const module = await api();

  fakeFetch(
    json(
      { detail: "Application link unavailable." },
      404
    )
  );

  await assert.rejects(
    () => module.getPublicRequisition(
      applicationLinkTestToken
    ),
    (err) => err.status === 404
  );
});
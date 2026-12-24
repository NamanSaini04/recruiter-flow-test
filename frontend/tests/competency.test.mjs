import test from "node:test";
import assert from "node:assert/strict";

// Load a test-specific module instance: api.js captures its base URL at
// import time and other test files may already have imported it with another
// configuration when Node runs without process isolation.
const previousEnv = {
  NEXT_PUBLIC_INVITE_ONLY: process.env.NEXT_PUBLIC_INVITE_ONLY,
  NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL,
};
process.env.NEXT_PUBLIC_INVITE_ONLY = "false";
process.env.NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000";

let api;
try {
  api = await import("../components/api.js?competency-test");
} finally {
  for (const [key, value] of Object.entries(previousEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
}
const {
  validateCompetencyFramework,
  prepareCompetencyFramework,
  generateCompetencies,
  approveCompetencyFramework,
} = api;

function framework() {
  return {
    competencies: [
      {
        name: "Python",
        description: "Programming proficiency",
        weight: 60,
      },
      {
        name: "SQL",
        description: "Data querying skills",
        weight: 40,
      },
    ],
  };
}

function input() {
  return {
    title: "AI Engineer",
    job_description: "Python and SQL required.",
    hiring_manager_notes: "Production experience preferred.",
  };
}

function jsonResponse(value, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: {
      "Content-Type": "application/json",
    },
  });
}

test("valid competency framework is accepted", () => {
  assert.deepEqual(
    validateCompetencyFramework(framework()),
    framework()
  );
});

test("competency text is trimmed", () => {
  const value = framework();
  value.competencies[0].name = " Python ";

  assert.equal(
    validateCompetencyFramework(value).competencies[0].name,
    "Python"
  );
});

const invalidCases = [
  ["empty framework", (v) => {
    v.competencies = [];
  }],

  ["incorrect total", (v) => {
    v.competencies[0].weight = 50;
  }],

  ["duplicate names", (v) => {
    v.competencies[1].name = "python";
  }],

  ["fractional weight", (v) => {
    v.competencies[0].weight = 60.5;
  }],

  ["string weight", (v) => {
    v.competencies[0].weight = "60";
  }],

  ["unexpected field", (v) => {
    v.competencies[0].extra = true;
  }],

  ["blank description", (v) => {
    v.competencies[0].description = "   ";
  }],

  ["excessive competency count", (v) => {
    v.competencies = Array.from(
      { length: 11 },
      (_, i) => ({
        name: `Skill ${i}`,
        description: "Description",
        weight: 10,
      })
    );
  }],
];

for (const [name, modify] of invalidCases) {
  test(`rejects ${name}`, () => {
    const value = framework();
    modify(value);

    assert.throws(() => {
      validateCompetencyFramework(value);
    });
  });
}

test("form weights convert to integers", () => {
  const rows = framework().competencies.map((item) => ({
    ...item,
    weight: String(item.weight),
  }));

  assert.deepEqual(
    prepareCompetencyFramework(rows),
    framework()
  );
});

test("empty form explicitly clears framework", () => {
  assert.equal(
    prepareCompetencyFramework([]),
    null
  );
});

test("invalid numeric form input is rejected", () => {
  const rows = framework().competencies;

  rows[0].weight = "60.5";

  assert.throws(() => {
    prepareCompetencyFramework(rows);
  });
});

test("generates competencies using authenticated POST", async (t) => {
  let captured;

  t.mock.method(globalThis, "fetch", async (url, options) => {
    captured = { url, options };
    return jsonResponse(framework());
  });

  const result = await generateCompetencies(
    "client-123",
    input(),
    "test-token"
  );

  assert.deepEqual(result, framework());

  assert.ok(
    String(captured.url).endsWith(
      "/clients/client-123/competencies"
    )
  );

  assert.equal(captured.options.method, "POST");

  const headers = new Headers(captured.options.headers);

  assert.equal(
    headers.get("Authorization"),
    "Bearer test-token"
  );

  assert.deepEqual(
    JSON.parse(captured.options.body),
    input()
  );
});

test("rejects invalid AI response", async (t) => {
  const invalid = framework();
  invalid.competencies[0].weight = 50;

  t.mock.method(globalThis, "fetch", async () => {
    return jsonResponse(invalid);
  });

  await assert.rejects(
    generateCompetencies(
      "client-123", input(), "test-token"
    ),
    /100%/
  );
});

test("preserves provider failure status", async (t) => {
  t.mock.method(globalThis, "fetch", async () => {
    return jsonResponse(
      { detail: "AI unavailable" },
      503
    );
  });

  await assert.rejects(
    generateCompetencies(
      "client-123", input(), "test-token"
    ),
    (err) => err.status === 503
  );
});

test("missing job description prevents request", async (t) => {
  let requested = false;

  t.mock.method(globalThis, "fetch", async () => {
    requested = true;
    return jsonResponse(framework());
  });

  await assert.rejects(
    generateCompetencies(
      "client-123",
      { ...input(), job_description: "" },
      "test-token"
    ),
    /job description/
  );

  assert.equal(requested, false);
});

test("rejects excessive AI-generated competencies", async (t) => {
  const value = {
    competencies: Array.from(
      { length: 8 },
      (_, i) => ({
        name: `Skill ${i}`,
        description: "Relevant competency",
        weight: i < 4 ? 13 : 12,
      })
    ),
  };

  t.mock.method(globalThis, "fetch", async () => {
    return jsonResponse(value);
  });

  await assert.rejects(
    generateCompetencies(
      "client-123", input(), "test-token"
    ),
    /Unexpected AI competency response/
  );
});

function approvedRecord() {
  return {
    id: "job-id",
    client_id: "client-id",
    owner_id: "owner-id",
    status: "Draft",
    competency_framework: framework(),
    competency_revision: 0,
    competency_approved_by: "owner-id",
    competency_approved_at: "2026-12-19T10:00:00Z",
  };
}

test("competency approval sends correct request", async (t) => {
  const fetchMock = t.mock.method(
    globalThis,
    "fetch",
    async (url, options) => {
      assert.equal(
        url,
        "http://127.0.0.1:8000/clients/client-id/jobs/job-id/competencies/approve"
      );

      assert.equal(options.method, "POST");
      assert.equal(
        options.headers.Authorization,
        "Bearer test-token"
      );

      assert.deepEqual(JSON.parse(options.body), {
        expected_revision: 0,
      });

      return jsonResponse(approvedRecord());
    }
  );

  const result = await approveCompetencyFramework(
    "client-id",
    "job-id",
    0,
    "test-token"
  );

  assert.deepEqual(result, approvedRecord());
  assert.equal(fetchMock.mock.callCount(), 1);
});

const invalidApprovalRevisions = [
  undefined,
  null,
  -1,
  true,
  "0",
  2.5,
  2147483648,
];

for (const [index, revision] of invalidApprovalRevisions.entries()) {
  test(`invalid approval revision ${index} is rejected`, async (t) => {
    const fetchMock = t.mock.method(
      globalThis,
      "fetch",
      async () => jsonResponse(approvedRecord())
    );

    await assert.rejects(
      () =>
        approveCompetencyFramework(
          "client-id",
          "job-id",
          revision,
          "test-token"
        ),
      /Invalid competency revision/
    );

    assert.equal(fetchMock.mock.callCount(), 0);
  });
}

const missingApprovalInputs = [
  ["", "job-id", 0, "test-token"],
  ["client-id", "", 0, "test-token"],
  ["client-id", "job-id", 0, ""],
];

for (const [index, args] of missingApprovalInputs.entries()) {
  test(`missing approval input ${index} is rejected`, async (t) => {
    const fetchMock = t.mock.method(
      globalThis,
      "fetch",
      async () => jsonResponse(approvedRecord())
    );

    await assert.rejects(
      () => approveCompetencyFramework(...args)
    );

    assert.equal(fetchMock.mock.callCount(), 0);
  });
}

const invalidApprovalResponses = [
  null,
  [],
  {},
  { ...approvedRecord(), id: "wrong-job" },
  { ...approvedRecord(), client_id: "wrong-client" },
  { ...approvedRecord(), status: "Active" },
  { ...approvedRecord(), competency_revision: 1 },
  { ...approvedRecord(), competency_approved_by: "wrong-owner" },
  { ...approvedRecord(), competency_approved_at: "invalid-date" },
  { ...approvedRecord(), competency_framework: null },
];

for (const [index, value] of invalidApprovalResponses.entries()) {
  test(`invalid approval response ${index} is rejected`, async (t) => {
    t.mock.method(
      globalThis,
      "fetch",
      async () => jsonResponse(value)
    );

    await assert.rejects(
      () =>
        approveCompetencyFramework(
          "client-id",
          "job-id",
          0,
          "test-token"
        )
    );
  });
}

for (const status of [401, 404, 409, 503]) {
  test(`approval preserves HTTP ${status}`, async (t) => {
    t.mock.method(
      globalThis,
      "fetch",
      async () =>
        jsonResponse(
          { detail: "Approval request failed." },
          status
        )
    );

    await assert.rejects(
      () =>
        approveCompetencyFramework(
          "client-id",
          "job-id",
          0,
          "test-token"
        ),
      (error) =>
        error.status === status &&
        error.message === "Approval request failed."
    );
  });
}

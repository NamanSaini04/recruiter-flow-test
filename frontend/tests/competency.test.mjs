import test from "node:test";
import assert from "node:assert/strict";

process.env.NEXT_PUBLIC_INVITE_ONLY = "false";
process.env.NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000";

const {
  validateCompetencyFramework,
  prepareCompetencyFramework,
  generateCompetencies,
} = await import("../components/api.js");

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
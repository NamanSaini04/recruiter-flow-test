import assert from "node:assert/strict";
import { afterEach, test, mock } from "node:test";

const CLIENT = "10000000-0000-4000-8000-000000000001";
const JOB = "10000000-0000-4000-8000-000000000002";
const APP = "10000000-0000-4000-8000-000000000003";
const LINK = "10000000-0000-4000-8000-000000000004";

const root =
  `/clients/${CLIENT}/jobs/${JOB}/applications`;

const pdf = "%PDF-1.4\nsynthetic fixture\n%%EOF";
const previous = process.env.NEXT_PUBLIC_INVITE_ONLY;

let moduleId = 0;

async function api() {
  process.env.NEXT_PUBLIC_INVITE_ONLY = "true";

  return import(
    `../components/api.js?candidateTest=${++moduleId}`
  );
}

afterEach(() => {
  mock.restoreAll();

  if (previous === undefined) {
    delete process.env.NEXT_PUBLIC_INVITE_ONLY;
  } else {
    process.env.NEXT_PUBLIC_INVITE_ONLY = previous;
  }
});

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json",
    },
  });
}

function fakeFetch(response) {
  return mock.method(
    globalThis,
    "fetch",
    async () => response
  );
}

function payload() {
  const data = new FormData();

  data.append("candidate_name", "Demo Candidate");

  data.append(
    "candidate_email",
    "feature15.demo@example.com"
  );

  data.append(
    "answers",
    JSON.stringify([
      {
        question_id: 1,
        answer: "Used Python.",
      },
    ])
  );

  data.append("privacy_acknowledged", "true");

  data.append(
    "cv",
    new Blob([pdf], { type: "application/pdf" }),
    "cv.pdf"
  );

  return data;
}

const applicant = {
  id: APP,
  job_id: JOB,
  candidate_name: "Demo Candidate",
  candidate_email: "feature15.demo@example.com",
  cv_size_bytes: pdf.length,

  answers: [
    {
      question_id: 1,
      answer: "Used Python.",
    },
  ],

  screening_revision: 2,
  status: "Applied",
  submitted_at: "2026-12-20T10:00:00Z",
};

test(
  "public submission sends multipart form without recruiter credentials",
  async () => {
    const { submitCandidateApplication } = await api();

    const fetch = fakeFetch(
      json({ status: "received" }, 202)
    );

    const body = payload();

    assert.deepEqual(
      await submitCandidateApplication(LINK, body),
      { status: "received" }
    );

    const [url, options] =
      fetch.mock.calls[0].arguments;

    assert.equal(
      url,
      `/public/requisitions/${LINK}/applications`
    );

    assert.equal(options.method, "POST");
    assert.equal(options.body, body);
    assert.equal(options.cache, "no-store");

    assert.equal(
      Object.hasOwn(options.headers, "Authorization"),
      false
    );

    assert.equal(
      Object.hasOwn(options.headers, "Content-Type"),
      false
    );
  }
);

test(
  "invalid public token never reaches fetch",
  async () => {
    const { submitCandidateApplication } = await api();

    const fetch = fakeFetch(
      json({ status: "received" })
    );

    await assert.rejects(() =>
      submitCandidateApplication("invalid", payload())
    );

    assert.equal(fetch.mock.calls.length, 0);
  }
);

test(
  "malformed submission receipt is rejected",
  async () => {
    const { submitCandidateApplication } = await api();

    fakeFetch(json({ status: "unknown" }, 202));

    await assert.rejects(() =>
      submitCandidateApplication(LINK, payload())
    );
  }
);

test(
  "applicant listing is scoped to an authenticated requisition",
  async () => {
    const { getJobApplications } = await api();

    const fetch = fakeFetch(
      json({
        applications: [applicant],
        has_more: false,
      })
    );

    assert.deepEqual(
      await getJobApplications(
        CLIENT,
        JOB,
        "fake-token",
        25
      ),
      {
        applications: [applicant],
        has_more: false,
      }
    );

    const [url, options] =
      fetch.mock.calls[0].arguments;

    assert.equal(
      url,
      root + "?limit=25&offset=25"
    );

    assert.equal(options.method, "GET");

    assert.equal(
      options.headers.Authorization,
      "Bearer fake-token"
    );

    assert.equal(options.cache, "no-store");
  }
);

test(
  "list fails without recruiter token",
  async () => {
    const { getJobApplications } = await api();

    const fetch = fakeFetch(
      json({
        applications: [],
        has_more: false,
      })
    );

    await assert.rejects(() =>
      getJobApplications(CLIENT, JOB, "")
    );

    assert.equal(fetch.mock.calls.length, 0);
  }
);

test("applicant terms remain scoped, precise and optional for older records", async () => {
  const { getJobApplications } = await api();
  const terms = {current_salary:"0.00",expected_salary:"12500.50",salary_currency:"AED",salary_period:"monthly",notice_period_days:0};
  const fetch = fakeFetch(json({applications:[{...applicant,...terms}],has_more:false}));
  assert.deepEqual((await getJobApplications(CLIENT, JOB, "fake-token")).applications[0], {...applicant,...terms});
  fetch.mock.mockImplementation(async () => json({applications:[{...applicant,...terms,expected_salary:12500.5}],has_more:false}));
  await assert.rejects(getJobApplications(CLIENT, JOB, "fake-token"), /Invalid applicant data/);
  fetch.mock.mockImplementation(async () => json({applications:[applicant],has_more:false}));
  assert.deepEqual((await getJobApplications(CLIENT, JOB, "fake-token")).applications[0], applicant);
});

test("applicant contact details remain scoped and reject unsafe profile URLs", async () => {
  const { getJobApplications } = await api();
  const contact = {mobile_number: "+971 50 123 4567", current_location: "Fictional City", linkedin_url: "https://www.linkedin.com/in/fictional-engineer/", work_status: "Available to work"};
  const fetch = fakeFetch(json({applications:[{...applicant,...contact}],has_more:false}));
  assert.deepEqual((await getJobApplications(CLIENT, JOB, "fake-token")).applications[0], {...applicant,...contact});
  fetch.mock.mockImplementation(async () => json({applications:[{...applicant,...contact,linkedin_url:"javascript:alert(1)"}],has_more:false}));
  await assert.rejects(getJobApplications(CLIENT, JOB, "fake-token"), /Invalid applicant data/);
  fetch.mock.mockImplementation(async () => json({applications:[{...applicant,mobile_number:null}],has_more:false}));
  await assert.rejects(getJobApplications(CLIENT, JOB, "fake-token"), /Invalid applicant data/);
});

test(
  "applicant belonging to another job is rejected",
  async () => {
    const { getJobApplications } = await api();

    fakeFetch(
      json({
        applications: [
          {
            ...applicant,
            job_id: CLIENT,
          },
        ],
        has_more: false,
      })
    );

    await assert.rejects(() =>
      getJobApplications(CLIENT, JOB, "fake-token")
    );
  }
);

test(
  "CV download returns a PDF blob via the authenticated API",
  async () => {
    const { downloadApplicationCV } = await api();

    const fetch = fakeFetch(
      new Response(pdf, {
        headers: {
          "Content-Type": "application/pdf",
        },
      })
    );

    const blob = await downloadApplicationCV(
      CLIENT,
      JOB,
      APP,
      "fake-token"
    );

    assert.ok(blob instanceof Blob);
    assert.equal(await blob.text(), pdf);

    const [url, options] =
      fetch.mock.calls[0].arguments;

    assert.equal(url, root + "/" + APP + "/cv");

    assert.equal(
      options.headers.Authorization,
      "Bearer fake-token"
    );

    assert.equal(options.cache, "no-store");
  }
);

test(
  "CV download refuses a JSON success response",
  async () => {
    const { downloadApplicationCV } = await api();

    fakeFetch(json({ message: "not a PDF" }));

    await assert.rejects(
      () =>
        downloadApplicationCV(
          CLIENT,
          JOB,
          APP,
          "fake-token"
        ),
      /Invalid CV response/
    );
  }
);

test(
  "CV download preserves a 401 auth error",
  async () => {
    const { downloadApplicationCV } = await api();

    fakeFetch(
      json(
        { detail: "Authentication required." },
        401
      )
    );

    await assert.rejects(
      () =>
        downloadApplicationCV(
          CLIENT,
          JOB,
          APP,
          "fake-token"
        ),
      (error) => error.status === 401
    );
  }
);

test(
  "CV download refuses a missing token before contacting server",
  async () => {
    const { downloadApplicationCV } = await api();

    const fetch = fakeFetch(
      new Response(pdf, {
        headers: {
          "Content-Type": "application/pdf",
        },
      })
    );

    await assert.rejects(() =>
      downloadApplicationCV(CLIENT, JOB, APP, "")
    );

    assert.equal(fetch.mock.calls.length, 0);
  }
);

test('CV download accepts DOCX and rejects oversized streams', async () => {
  const {downloadApplicationCV} = await api();
  const type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
  const mocked = fakeFetch(new Response('fictional Word bytes', {headers:{'Content-Type':type}}));
  const blob = await downloadApplicationCV(CLIENT, JOB, APP, 'fake-token');
  assert.equal(blob.type, type);
  assert.equal(await blob.text(), 'fictional Word bytes');
  mocked.mock.mockImplementation(async () => new Response('x', {headers:{'Content-Type':type,'Content-Length':'10485761'}}));
  await assert.rejects(() => downloadApplicationCV(CLIENT, JOB, APP, 'fake-token'), /Invalid CV file size/);
  const oversized = new ReadableStream({start(controller) { controller.enqueue(new Uint8Array(10*1024*1024+1)); controller.close(); }});
  mocked.mock.mockImplementation(async () => new Response(oversized, {headers:{'Content-Type':type}}));
  await assert.rejects(() => downloadApplicationCV(CLIENT, JOB, APP, 'fake-token'), /Invalid CV file size/);
});

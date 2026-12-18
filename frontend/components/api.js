export const invitedStaging =
  process.env.NEXT_PUBLIC_INVITE_ONLY === "true";

const base = invitedStaging
  ? ""
  : process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function request(
  path,
  { token, body, method, formData } = {}
) {
  if (body !== undefined && formData !== undefined) {
    throw new Error("Provide either body or formData, not both.");
  }

  const options = {
    method: method ?? (
      body === undefined && formData === undefined
        ? "GET"
        : "POST"
    ),
    cache: "no-store",
    headers: {
      ...(body !== undefined && {
        "Content-Type": "application/json",
      }),
      ...(token && { Authorization: "Bearer " + token }),
    },
    ...(formData !== undefined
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
"use client";

export function CompetencyEditor({
  rows,
  onChange,
  onGenerate,
  busy,
}) {
  const weights = rows.map((item) => {
    const raw = String(item.weight ?? "").trim();
    const number = /^\d+$/.test(raw) ? Number(raw) : 0;

    return Number.isSafeInteger(number) ? number : 0;
  });

  const total = weights.reduce(
    (sum, weight) => sum + weight,
    0
  );

  const validWeights =
    rows.length > 0 &&
    weights.every((weight) => weight >= 1 && weight <= 100) &&
    total === 100;

  function updateRow(index, field, value) {
    onChange(
      rows.map((item, i) =>
        i === index
          ? { ...item, [field]: value }
          : item
      )
    );
  }

  function addRow() {
    if (rows.length >= 10) return;

    onChange([
      ...rows,
      {
        name: "",
        description: "",
        weight: rows.length === 0 ? "100" : "",
      },
    ]);
  }

  function removeRow(index) {
    onChange(
      rows.filter((_, i) => i !== index)
    );
  }

  function balanceWeights() {
    if (rows.length === 0) return;

    const base = Math.floor(100 / rows.length);
    const remainder = 100 % rows.length;

    onChange(
      rows.map((item, i) => ({
        ...item,
        weight: String(base + (i < remainder ? 1 : 0)),
      }))
    );
  }

  return (
    <section className="competency-editor">
      <h3>Competency framework</h3>

      <button
        type="button"
        className="btn"
        disabled={busy}
        onClick={onGenerate}
      >
        Generate AI competencies
      </button>

      {rows.length === 0 && (
        <p>No competencies added yet.</p>
      )}

      {rows.map((item, index) => (
        <fieldset
          key={index}
          className="competency-row"
          disabled={busy}
        >
          <legend>Competency {index + 1}</legend>

          <div className="field-row">
            <label>
              Competency name

              <input
                type="text"
                value={item.name}
                maxLength={120}
                required
                onChange={(event) =>
                  updateRow(
                    index,
                    "name",
                    event.target.value
                  )
                }
              />
            </label>

            <label>
              Weight (%)

              <input
                type="number"
                min={1}
                max={100}
                step={1}
                required
                value={item.weight}
                onChange={(event) =>
                  updateRow(
                    index,
                    "weight",
                    event.target.value
                  )
                }
              />
            </label>
          </div>

          <label>
            Description

            <textarea
              rows={3}
              maxLength={500}
              required
              value={item.description}
              onChange={(event) =>
                updateRow(
                  index,
                  "description",
                  event.target.value
                )
              }
            />
          </label>

          <button
            type="button"
            className="link-button"
            onClick={() => removeRow(index)}
          >
            Remove competency
          </button>
        </fieldset>
      ))}

      <button
        type="button"
        className="link-button"
        disabled={busy || rows.length >= 10}
        onClick={addRow}
      >
        + Add competency
      </button>

      {rows.length > 0 && (
        <>
          <button
            type="button"
            className="link-button"
            disabled={busy}
            onClick={balanceWeights}
          >
            Redistribute weights equally
          </button>

          <p aria-live="polite">
            Total weight: {total}%

            {validWeights ? " — Valid" : " — Invalid"}
          </p>

          {!validWeights && (
            <small>
              Each weight must be a whole number from
              1 to 100, and the total must equal 100%.
            </small>
          )}
        </>
      )}
    </section>
  );
}
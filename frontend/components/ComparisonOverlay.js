import { useState } from "react";
import { comparisonOverlay } from "./overlayModel";
import { radarPoints } from "./radarModel";
import { RadarAxes } from "./RadarAxes";

const lineStyles = ["solid", "long dashes", "short dashes", "dash and dot"];
const labelFor = (selected, index) => `${selected[index].label}${selected[index].kind === "hunt" ? " (unverified profile title)" : ""}`;

export function ComparisonOverlay({ items, selected }) {
  const [mode, setMode] = useState("original");
  const data = comparisonOverlay(items, mode);
  return <section aria-label="Combined competency radar" className="comparison-overlay">
    <h5>Combined competency radar</h5>
    <p>Only matching captured competency names, definitions and weights share axes. Assessments may still use different models, evidence or coverage; this is not a ranking or a hiring decision.</p>
    <fieldset><legend>Scores to display</legend>
      <label><input type="radio" name="comparison-overlay-score" value="original" checked={mode === "original"} onChange={() => setMode("original")} /> Original AI scores</label>{" "}
      <label><input type="radio" name="comparison-overlay-score" value="effective" checked={mode === "effective"} onChange={() => setMode("effective")} /> Effective scores (original unless manually overridden)</label>
    </fieldset>
    {data.reason === "assessments" && <p>At least two selected candidates need saved assessments to draw a combined chart.</p>}
    {data.reason === "framework" && <p>Combined chart unavailable: captured frameworks must have at least three matching competency names, definitions and weights. Review the individual assessments below.</p>}
    {data.reason === "selection" && <p>Choose two to four candidates to compare.</p>}
    {data.axis && <>
      {data.missingAssessments.length > 0 && <p>No saved assessment for: {data.missingAssessments.map(index => labelFor(selected, index)).join(", ")}.</p>}
      {data.series.some(series => !series.complete) && <p>Missing scores are not plotted. A complete set of {mode === "original" ? "original AI" : "effective"} values is required for each candidate.</p>}
      {data.series.filter(series => series.complete).length < 2 ? <p>At least two candidates need complete scores for this chart.</p> : <>
        <p>The outer ring is 100; the centre is 0. Axis numbers correspond to the table below.</p>
        <div className="comparison-overlay-plot">
        <svg className="comparison-radar" viewBox="-45 -22 330 284" aria-hidden="true" focusable="false">
          {[25, 50, 75, 100].map(level => <polygon key={level} className="radar-grid" points={radarPoints(data.axis.map(() => level))} />)}
          <RadarAxes axes={data.axis} />
          {data.series.filter(series => series.complete).map(series => <polygon key={series.index} className={`overlay-polygon overlay-series-${series.index}`} points={radarPoints(series.scores)} />)}
        </svg>
        <ul className="comparison-overlay-legend">{data.series.filter(series => series.complete).map(series => <li key={series.index}><span className={`overlay-swatch overlay-series-${series.index}`} aria-hidden="true" /> {series.index + 1}. {labelFor(selected, series.index)} — {lineStyles[series.index]}</li>)}</ul>
        </div>
      </>}
      <div className="comparison-table-region" role="region" aria-label="Scrollable combined radar values" tabIndex={0}>
        <table className="radar-values"><caption>Captured {mode === "original" ? "original AI" : "effective"} scores for the shared framework</caption>
          <thead><tr><th scope="col">Axis and captured weight</th>{data.series.map(series => <th scope="col" key={series.index}>{series.index + 1}. {labelFor(selected, series.index)}</th>)}</tr></thead>
          <tbody>{data.axis.map((axis, axisIndex) => <tr key={axis.name}><th scope="row">{axisIndex + 1}. {axis.name} ({axis.weight}%)</th>{data.series.map(series => <td key={series.index}>{series.scores[axisIndex] === null ? "Not available" : `${series.scores[axisIndex]} / 100`}{mode === "effective" && (series.rows[axisIndex].overridden ? " (manual override)" : " (no override)")}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </>}
  </section>;
}

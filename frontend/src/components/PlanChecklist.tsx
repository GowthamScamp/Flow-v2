import type { PlanStep } from "../ws/events";

/** The agent's live plan: steps tick from pending -> active -> done as it works.
 *  The backend republishes the whole list on every change, so this is a pure render.
 *  Once the run is over (`running` false) nobody works on its active step. */
export function PlanChecklist({ steps, running }: { steps: PlanStep[]; running: boolean }) {
  if (steps.length === 0) {
    return <p className="empty-sidebar">No plan yet.</p>;
  }

  const done = steps.filter((s) => s.status === "done").length;

  return (
    <div className="plan-checklist">
      <ol>
        {steps.map((step, i) => (
          <li key={`${i}-${step.text}`} className={step.status}>
            <Marker status={step.status} running={running} />
            <span>{step.text}</span>
          </li>
        ))}
      </ol>
      <p className="plan-progress">
        {done}/{steps.length} complete
      </p>
    </div>
  );
}

function Marker({ status, running }: { status: PlanStep["status"]; running: boolean }) {
  if (status === "done") {
    return (
      <span className="plan-marker done" role="img" aria-label="Done:">
        ✓
      </span>
    );
  }
  if (status === "active" && !running) {
    return <span className="plan-marker" role="img" aria-label="Not finished:" />;
  }
  if (status === "active") {
    return <span className="plan-marker active" role="img" aria-label="In progress:" />;
  }
  return <span className="plan-marker" role="img" aria-label="Not started:" />;
}

import type { PlanStep } from "../ws/events";

/** The agent's live plan: steps tick from pending -> active -> done as it works.
 *  The backend republishes the whole list on every change, so this is a pure render. */
export function PlanChecklist({ steps }: { steps: PlanStep[] }) {
  if (steps.length === 0) {
    return <p className="empty-sidebar">No plan yet.</p>;
  }

  const done = steps.filter((s) => s.status === "done").length;

  return (
    <div className="plan-checklist">
      <ol>
        {steps.map((step, i) => (
          <li key={`${i}-${step.text}`} className={step.status}>
            <Marker status={step.status} />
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

function Marker({ status }: { status: PlanStep["status"] }) {
  if (status === "done") {
    return (
      <span className="plan-marker done" role="img" aria-label="Done:">
        ✓
      </span>
    );
  }
  if (status === "active") {
    return <span className="plan-marker active" role="img" aria-label="In progress:" />;
  }
  return <span className="plan-marker" role="img" aria-label="Not started:" />;
}

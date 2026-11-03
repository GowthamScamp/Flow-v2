import { ClipboardCheck } from "lucide-react";
import type { PermissionMode } from "../api/types";

/** What the agent is told when a plan is approved. */
export const PLAN_APPROVED_PROMPT = "The plan is approved. Carry it out, then check that it works.";

/**
 * Plan mode's end: nothing has changed yet, and the next step is the person's.
 * Replying in the composer keeps planning, so that needs no button of its own.
 */
export function PlanApprovalCard({
  onApprove,
  disabled,
}: {
  onApprove: (mode: PermissionMode) => void;
  disabled: boolean;
}) {
  return (
    <section className="plan-approval" aria-label="Approve the plan">
      <header>
        <ClipboardCheck aria-hidden size={14} />
        <strong>Ready to carry out this plan?</strong>
      </header>
      <p>Nothing has changed yet. Reply below to refine the plan, or continue:</p>
      <div className="plan-approval-actions">
        <button
          type="button"
          className="primary-action"
          disabled={disabled}
          title="Edits and commands wait for your approval"
          onClick={() => onApprove("supervised")}
        >
          Continue as Edit
        </button>
        <button
          type="button"
          className="secondary-action"
          disabled={disabled}
          title="Edits apply and safe commands run; anything else asks"
          onClick={() => onApprove("auto_edit")}
        >
          Continue as Auto
        </button>
      </div>
    </section>
  );
}

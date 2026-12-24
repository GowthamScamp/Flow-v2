import { describe, expect, it } from "vitest";
import samples from "./contract.json";
import { normalizeServerEvent } from "./events";

/** Written by the server's own code: backend/tests/test_event_contract.py. */
describe("the events the server sends", () => {
  it.each(samples.map((sample, index) => ({ ...sample, name: `${sample.type} (${index})` })))(
    "can be read: $name",
    ({ type, payload }) => {
      const event = normalizeServerEvent({
        version: "2.0",
        type,
        session_id: "session-1",
        run_id: "run-1",
        turn_id: "turn-1",
        sequence: 1,
        timestamp: 1_700_000_000,
        payload,
      });

      expect(event).not.toBeNull();
    },
  );
});

import { describe, expect, it } from "vitest";
import { sandboxTier } from "./sandboxTier";

describe("sandboxTier", () => {
  it("is plain about commands on this computer", () => {
    const tier = sandboxTier("trusted-host");
    expect(tier?.label).toBe("On this computer");
    expect(tier?.tone).toBe("open");
    expect(tier?.detail).toContain("not isolation");
  });

  it("names Docker, whatever the image", () => {
    expect(sandboxTier("docker:python:3.12")?.label).toBe("In Docker");
    expect(sandboxTier("docker")?.tone).toBe("isolated");
  });

  it("says when commands are off", () => {
    expect(sandboxTier("no-exec")?.label).toBe("Commands off");
    // Where the switch is, by the name it has there.
    expect(sandboxTier("no-exec")?.detail).toContain(
      "Settings → Permissions & sandbox → “Where commands run”.",
    );
  });

  it("shows nothing it does not know", () => {
    expect(sandboxTier(null)).toBeNull();
    expect(sandboxTier("")).toBeNull();
    expect(sandboxTier("mock")).toBeNull();
  });
});

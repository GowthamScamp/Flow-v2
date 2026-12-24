import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearDraft, flushDrafts, getDraft, reloadDrafts, setDraft } from "./unsavedDrafts";

const KEY = "flow:unsaved:";
const big = (letter: string) => letter.repeat(900_000);

/** Storage that holds `limit` characters, as a browser's does. */
function limitStorage(limit: number) {
  const real = Storage.prototype.setItem;
  return vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (
    this: Storage,
    key: string,
    value: string,
  ) {
    let used = key.length + value.length;
    for (let index = 0; index < this.length; index += 1) {
      const other = this.key(index) ?? "";
      if (other !== key) used += other.length + (this.getItem(other)?.length ?? 0);
    }
    if (used > limit) throw new DOMException("full", "QuotaExceededError");
    real.call(this, key, value);
  });
}

describe("unsaved drafts in storage", () => {
  beforeEach(() => {
    localStorage.clear();
    reloadDrafts();
    vi.useFakeTimers({ now: 1_800_000_000_000 });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    reloadDrafts();
    localStorage.clear();
  });

  function type(key: string, text: string) {
    vi.advanceTimersByTime(1_000);
    setDraft(key, text);
    flushDrafts();
  }

  it("leaves room for the rest of the app: the oldest give way", () => {
    for (const key of ["a", "b", "c", "d", "e"]) type(key, big(key));

    expect(localStorage.getItem(`${KEY}e`)).not.toBeNull();
    expect(localStorage.getItem(`${KEY}a`)).toBeNull();
    let stored = 0;
    for (let index = 0; index < localStorage.length; index += 1) {
      stored += localStorage.getItem(localStorage.key(index) ?? "")?.length ?? 0;
    }
    expect(stored).toBeLessThan(3_100_000);
    // In this window nothing is gone.
    expect(getDraft("a")?.text).toBe(big("a"));
  });

  it("stores the text being typed when storage is full, not the older ones", () => {
    type("old", big("o"));
    type("newer", big("n"));
    limitStorage(1_900_000);
    type("typing", big("t"));

    expect(localStorage.getItem(`${KEY}typing`)).toContain("ttt");
    expect(localStorage.getItem(`${KEY}old`)).toBeNull();
    expect(localStorage.getItem(`${KEY}newer`)).not.toBeNull();
    reloadDrafts();
    expect(getDraft("typing")?.text).toBe(big("t"));
  });

  it("stores a draft that gave way again once there is room", () => {
    for (const key of ["a", "b", "c", "d"]) type(key, big(key));
    expect(localStorage.getItem(`${KEY}a`)).toBeNull();

    clearDraft("d");
    flushDrafts();
    expect(localStorage.getItem(`${KEY}d`)).toBeNull();
    reloadDrafts();
    expect(getDraft("a")?.text).toBe(big("a"));
  });

  it("does not write again what is already stored", () => {
    type("a", "one");
    const write = vi.spyOn(Storage.prototype, "setItem");
    type("b", "two");
    expect(write.mock.calls.map(([key]) => key)).toEqual([`${KEY}b`]);
  });
});

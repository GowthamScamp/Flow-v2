import { describe, expect, it } from "vitest";
import { folderName, sameFolder } from "./folderPath";

describe("sameFolder", () => {
  it("ignores case and either slash on Windows", () => {
    expect(sameFolder("C:\\Users\\a\\Repo", "c:/users/a/repo", "win32")).toBe(true);
  });

  it("ignores case on macOS, whose file system does by default", () => {
    expect(sameFolder("/Users/a/Repo", "/users/a/repo", "darwin")).toBe(true);
  });

  it("keeps case on Linux, where /Proj and /proj are two folders", () => {
    expect(sameFolder("/home/a/Proj", "/home/a/proj", "linux")).toBe(false);
    expect(sameFolder("/home/a/proj", "/home/a/proj", "linux")).toBe(true);
  });

  it("does not care about a trailing separator", () => {
    expect(sameFolder("/home/a/proj/", "/home/a/proj", "linux")).toBe(true);
    expect(sameFolder("C:\\Repo\\", "C:\\Repo", "win32")).toBe(true);
  });

  it("does not match a folder inside another", () => {
    expect(sameFolder("C:\\Repo\\src", "C:\\Repo", "win32")).toBe(false);
  });
});

describe("folderName", () => {
  it("names a folder after its last part, whichever slash", () => {
    expect(folderName("C:\\Users\\a\\Repo\\")).toBe("Repo");
    expect(folderName("/home/a/proj")).toBe("proj");
  });
});

import { describe, expect, it } from "vitest";
import {
  applyMention,
  completedMentions,
  flattenTree,
  mentionAt,
  rankPaths,
  removeMention,
} from "./mentions";

describe("finding the mention under the caret", () => {
  it("finds a mention being typed at the end of the prompt", () => {
    expect(mentionAt("look at @cli", 12)).toEqual({ query: "cli", start: 8, end: 12 });
  });

  it("finds a bare @ with nothing typed yet, so the menu opens immediately", () => {
    expect(mentionAt("look at @", 9)).toEqual({ query: "", start: 8, end: 9 });
  });

  it("finds a mention at the very start of the prompt", () => {
    expect(mentionAt("@main.py explain this", 5)).toEqual({
      query: "main",
      start: 0,
      end: 5,
    });
  });

  it("ignores an email address", () => {
    // The `@` in an address is preceded by a word character, so it does not
    // open a mention. Without this every address typed into a prompt pops a
    // file menu partway through the domain.
    expect(mentionAt("mail gowtham@example.com", 20)).toBeNull();
  });

  it("stops at whitespace rather than reaching back to an earlier mention", () => {
    expect(mentionAt("@one two", 8)).toBeNull();
  });

  it("returns nothing when there is no @ at all", () => {
    expect(mentionAt("just a prompt", 13)).toBeNull();
  });

  it("takes only the text up to the caret, not the whole word", () => {
    // The caret sits after "cli" in "@client.ts"; completing should be based on
    // what has been typed so far, not on text the caret has not reached.
    expect(mentionAt("@client.ts", 4)).toEqual({ query: "cli", start: 0, end: 4 });
  });

  it("accepts the characters paths and qualified symbols actually contain", () => {
    expect(mentionAt("@src/api/client.ts", 18)?.query).toBe("src/api/client.ts");
    expect(mentionAt("@app\\llm\\base.py", 16)?.query).toBe("app\\llm\\base.py");
    expect(mentionAt("@app/x.py::Klass", 16)?.query).toBe("app/x.py::Klass");
  });

  it("refuses a query carrying a character no path or symbol has", () => {
    // These reach the body check rather than the whitespace scan: nothing here
    // is a space, so only the character allowlist can reject them. Once a
    // mention is followed by punctuation it is finished, and the menu should
    // close rather than search for "client.ts," or "client.ts)".
    expect(mentionAt("@two words", 10)).toBeNull();
    expect(mentionAt("see @client.ts,", 15)).toBeNull();
    expect(mentionAt("call @fn(x", 10)).toBeNull();
  });

  it("refuses a caret outside the text", () => {
    expect(mentionAt("@abc", 99)).toBeNull();
    expect(mentionAt("@abc", -1)).toBeNull();
  });
});

describe("applying a chosen mention", () => {
  it("replaces the typed fragment with the full value", () => {
    const token = mentionAt("look at @cli", 12)!;

    expect(applyMention("look at @cli", token, "src/api/client.ts")).toEqual({
      text: "look at @src/api/client.ts ",
      caret: 27,
    });
  });

  it("keeps the text that follows the mention", () => {
    const text = "check @cli then stop";
    const token = mentionAt(text, 10)!;

    expect(applyMention(text, token, "src/api/client.ts").text).toBe(
      "check @src/api/client.ts then stop",
    );
    expect(applyMention(text, token, "src/api/client.ts").caret).toBe(25);
  });

  it("leaves a trailing space, so the menu does not reopen on the chosen value", () => {
    const token = mentionAt("@a", 2)!;
    const result = applyMention("@a", token, "a.ts");

    expect(result.text.endsWith(" ")).toBe(true);
    expect(mentionAt(result.text, result.caret)).toBeNull();
  });
});

describe("the mentions a prompt already holds", () => {
  it("lists each once, when it is complete", () => {
    expect(completedMentions("see @a.ts and @b.ts then @a.ts again @c.t")).toEqual([
      "a.ts",
      "b.ts",
    ]);
  });

  it("removes one everywhere, and leaves pasted code as it was", () => {
    const code = "def main():\n    if ready:\n        run()";
    expect(removeMention(`fix @app/x.py please, @app/x.py\n${code}`, "app/x.py")).toBe(
      `fix please, \n${code}`,
    );
    // A longer path that starts the same is another file.
    expect(removeMention("@app/x.pyi stays", "app/x.py")).toBe("@app/x.pyi stays");
  });
});

describe("ranking file paths", () => {
  it("puts a basename match ahead of one buried in a directory name", () => {
    const ranked = rankPaths(["src/client-shims/deep/index.ts", "src/api/client.ts"], "client");

    expect(ranked[0]).toBe("src/api/client.ts");
  });

  it("prefers an exact basename over a longer one that merely starts with it", () => {
    const ranked = rankPaths(["src/api/client.test.ts", "src/api/client.ts"], "client.ts");

    expect(ranked[0]).toBe("src/api/client.ts");
  });

  it("prefers a basename match even when a weaker match has a shorter path", () => {
    // The tiers must decide before length does. Both of these contain "client",
    // so a flat substring match would fall straight through to the length
    // tiebreak and put the shorter, worse candidate first.
    const ranked = rankPaths(["client/a.ts", "zz/client.ts"], "client");

    expect(ranked[0]).toBe("zz/client.ts");
  });

  it("breaks a tie on the shorter path", () => {
    const ranked = rankPaths(["a/b/c/thing.ts", "a/thing.ts"], "thing");

    expect(ranked[0]).toBe("a/thing.ts");
  });

  it("matches a typed directory prefix", () => {
    const ranked = rankPaths(["other/x.ts", "src/api/client.ts"], "src/api");

    expect(ranked).toEqual(["src/api/client.ts"]);
  });

  it("treats a typed backslash as a separator, since Windows paths get pasted", () => {
    const ranked = rankPaths(["src/api/client.ts"], "src\\api");

    expect(ranked).toEqual(["src/api/client.ts"]);
  });

  it("drops paths that do not match at all", () => {
    expect(rankPaths(["src/api/client.ts"], "zzz")).toEqual([]);
  });

  it("offers the first few paths when nothing has been typed", () => {
    const paths = Array.from({ length: 20 }, (_unused, index) => `f${index}.ts`);

    expect(rankPaths(paths, "")).toHaveLength(8);
  });

  it("honours the requested limit", () => {
    const paths = Array.from({ length: 20 }, (_unused, index) => `thing${index}.ts`);

    expect(rankPaths(paths, "thing", 3)).toHaveLength(3);
  });
});

describe("flattening the workspace tree", () => {
  it("returns files and descends directories", () => {
    const tree = [
      {
        path: "src",
        kind: "directory" as const,
        children: [
          { path: "src/main.tsx", kind: "file" as const },
          {
            path: "src/api",
            kind: "directory" as const,
            children: [{ path: "src/api/client.ts", kind: "file" as const }],
          },
        ],
      },
      { path: "README.md", kind: "file" as const },
    ];

    expect(flattenTree(tree)).toEqual(["src/main.tsx", "src/api/client.ts", "README.md"]);
  });

  it("never offers a directory, which the agent cannot read as a file", () => {
    const tree = [{ path: "src", kind: "directory" as const, children: [] }];

    expect(flattenTree(tree)).toEqual([]);
  });

  it("survives a missing or malformed tree", () => {
    expect(flattenTree(undefined)).toEqual([]);
    expect(flattenTree([{ path: "ok", kind: "file" }, null as never])).toEqual(["ok"]);
  });
});

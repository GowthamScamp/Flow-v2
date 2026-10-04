import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";

const parsed = vi.hoisted(() => vi.fn());
vi.mock("react-markdown", () => ({
  default: ({ children }: { children: string }) => {
    parsed(children);
    return <p>{children}</p>;
  },
}));
import { MarkdownMessage } from "./MarkdownMessage";

it("parses a completed paragraph once while the answer's tail grows", () => {
  parsed.mockClear();
  const { rerender } = render(<MarkdownMessage text={"Finished paragraph.\n\nLive"} streaming />);
  for (let index = 0; index < 20; index++) {
    rerender(<MarkdownMessage text={`Finished paragraph.\n\nLive ${index}`} streaming />);
  }
  expect(parsed.mock.calls.filter(([text]) => text === "Finished paragraph.\n\n")).toHaveLength(1);
});

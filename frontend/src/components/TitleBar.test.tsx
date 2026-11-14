import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useProjects } from "../store/projects";
import { useSession } from "../store/session";
import { titleBarHeight, toHex, WindowFrame } from "./TitleBar";

beforeEach(() => {
  useSession.setState({ sessionId: null, sessionTitle: null, projectId: null });
});

afterEach(() => {
  delete window.flowDesktop;
  document.title = "";
});

function desktop(extra: Partial<FlowDesktopBridge> = {}) {
  window.flowDesktop = { titleBarHeight: 36, ...extra } as unknown as FlowDesktopBridge;
}

test("a browser keeps its own bar: no strip, nothing moved", () => {
  const { container } = render(
    <WindowFrame>
      <p>app</p>
    </WindowFrame>,
  );
  expect(container.querySelector(".title-bar")).toBeNull();
  expect(container.querySelector(".window-body")).toBeNull();
  expect(document.documentElement.style.getPropertyValue("--window-top")).toBe("");
});

test("the desktop app draws the strip above the app and moves overlays below it", () => {
  desktop();
  const { container, unmount } = render(
    <WindowFrame>
      <p>app</p>
    </WindowFrame>,
  );
  const strip = container.querySelector(".title-bar");
  expect(strip).not.toBeNull();
  expect(strip).toHaveAttribute("aria-hidden", "true");
  expect(container.querySelector(".window-body")).toHaveTextContent("app");
  expect(document.documentElement.style.getPropertyValue("--window-top")).toBe("36px");
  expect(document.documentElement).toHaveClass("has-title-bar");
  unmount();
  expect(document.documentElement.style.getPropertyValue("--window-top")).toBe("");
  expect(document.documentElement).not.toHaveClass("has-title-bar");
});

test("the strip and the window show the open conversation's title, live", () => {
  desktop();
  const { container } = render(
    <WindowFrame>
      <p>app</p>
    </WindowFrame>,
  );
  expect(container.querySelector(".title-bar-title")).toBeNull();
  expect(document.title).toBe("Flow");

  act(() => useSession.setState({ sessionId: "s1", sessionTitle: "Triton and its purpose" }));
  expect(container.querySelector(".title-bar-title")).toHaveTextContent("Triton and its purpose");
  expect(document.title).toBe("Triton and its purpose – Flow");

  act(() => useSession.setState({ sessionTitle: "Renamed" }));
  expect(document.title).toBe("Renamed – Flow");

  act(() => useSession.setState({ sessionId: null }));
  expect(container.querySelector(".title-bar-title")).toBeNull();
  expect(document.title).toBe("Flow");
});

test("inside a project the strip and the window read project / conversation (B-198)", () => {
  desktop();
  useProjects.setState({
    projects: [
      {
        id: "p1",
        name: "kaggle",
        instructions: "",
        created_at: 1,
        updated_at: 2,
        session_count: 1,
        origin_mode: "chat",
      },
    ],
  });
  const { container } = render(
    <WindowFrame>
      <p>app</p>
    </WindowFrame>,
  );

  act(() => useSession.setState({ sessionId: "s1", sessionTitle: "hi", projectId: "p1" }));
  expect(container.querySelector(".title-bar-title")).toHaveTextContent("kaggle / hi");
  expect(document.title).toBe("kaggle / hi – Flow");

  // Moved out of the project: the title alone again.
  act(() => useSession.setState({ projectId: null }));
  expect(document.title).toBe("hi – Flow");
  useProjects.setState({ projects: null });
});

test("the window buttons take the strip's colours, and follow a theme change", async () => {
  const setTitleBarColors = vi.fn();
  desktop({ setTitleBarColors });
  let background = "rgb(23, 24, 27)";
  const real = window.getComputedStyle;
  vi.spyOn(window, "getComputedStyle").mockImplementation((element, pseudo) => {
    if (element instanceof HTMLElement && element.classList.contains("title-bar")) {
      return { backgroundColor: background, color: "rgb(176, 178, 184)" } as CSSStyleDeclaration;
    }
    return real(element, pseudo);
  });
  render(
    <WindowFrame>
      <p>app</p>
    </WindowFrame>,
  );
  expect(setTitleBarColors).toHaveBeenLastCalledWith("#17181b", "#b0b2b8");

  background = "rgb(251, 251, 250)";
  await act(async () => {
    document.documentElement.classList.toggle("dark");
    await Promise.resolve();
  });
  expect(setTitleBarColors).toHaveBeenLastCalledWith("#fbfbfa", "#b0b2b8");
  // The same colours are not sent twice.
  const calls = setTitleBarColors.mock.calls.length;
  await act(async () => {
    document.documentElement.setAttribute("data-accent", "teal");
    await Promise.resolve();
  });
  expect(setTitleBarColors.mock.calls.length).toBe(calls);
  document.documentElement.removeAttribute("data-accent");
});

test("colours become #rrggbb, and anything else is refused", () => {
  expect(toHex("rgb(23, 24, 27)")).toBe("#17181b");
  expect(toHex("rgba(23, 24, 27, 1)")).toBe("#17181b");
  expect(toHex("rgb(23 24 27)")).toBe("#17181b");
  expect(toHex("#17181B")).toBe("#17181b");
  for (const value of ["rgba(0, 0, 0, 0)", "rgb(300, 0, 0)", "transparent", "red", ""]) {
    expect(toHex(value), value).toBeNull();
  }
});

test("only a sensible height turns the strip on", () => {
  for (const value of [0, -1, Number.NaN, "36"]) {
    window.flowDesktop = { titleBarHeight: value } as unknown as FlowDesktopBridge;
    expect(titleBarHeight()).toBe(0);
  }
  desktop();
  expect(titleBarHeight()).toBe(36);
  expect(screen.queryByText("Flow")).toBeNull();
});

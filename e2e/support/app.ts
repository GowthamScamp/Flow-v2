import {
  expect,
  type APIRequestContext,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from "@playwright/test";
import { LLM_BASE_URL, SEARCH_BASE_URL, TOKEN } from "./ports";

export type Scheme = "light" | "dark";

export interface Problem {
  kind:
    | "console.error"
    | "console.warning"
    | "pageerror"
    | "requestfailed"
    | "http"
    | "layout.overflow";
  text: string;
}

export interface AppPage {
  context: BrowserContext;
  page: Page;
  problems: Problem[];
}

/**
 * A browser page wired the way the desktop shell wires the renderer: the
 * preload bridge hands over the launch token, so the app authenticates exactly
 * as it does inside Electron.
 */
export async function openApp(
  browser: Browser,
  viewport: { width: number; height: number },
  colorScheme: Scheme,
  /** The desktop app's title strip, in px (ADR-056). A browser has none; E2E_TITLE_BAR=36
      gives a whole run the desktop's look. */
  titleBarHeight = Number(process.env.E2E_TITLE_BAR ?? 0),
): Promise<AppPage> {
  const context = await browser.newContext({ viewport, colorScheme });
  await context.addInitScript(
    ({ token, titleBarHeight }: { token: string; titleBarHeight: number }) => {
      const bridge = {
        titleBarHeight,
        getAuthToken: () => Promise.resolve(token),
        rendererReady: () => undefined,
        reportGround: () => undefined,
        notify: () => Promise.resolve(true),
        onOpenRoute: () => () => undefined,
      };
      Object.defineProperty(window, "flowDesktop", { value: bridge, configurable: true });
    },
    { token: TOKEN, titleBarHeight },
  );
  const page = await context.newPage();
  return { context, page, problems: watchProblems(page) };
}

/** Everything the devtools console would show, plus failed and error responses. */
export function watchProblems(page: Page): Problem[] {
  const problems: Problem[] = [];
  page.on("console", (message) => {
    const type = message.type();
    if (type === "error" || type === "warning") {
      // Chromium's GL driver notes a stall whenever WebGL reads a pixel back.
      // The code map's renderer (Sigma) finds the node under the pointer that
      // way, by design; the browser writes this, not the application.
      if (/GL Driver Message .*GPU stall due to ReadPixels/.test(message.text())) return;
      problems.push({ kind: `console.${type}`, text: message.text() });
    }
  });
  page.on("pageerror", (error) => problems.push({ kind: "pageerror", text: error.message }));
  page.on("requestfailed", (request) => {
    const reason = request.failure()?.errorText ?? "";
    // Navigations and polls cancelled by the page itself are not failures.
    if (!reason.includes("ERR_ABORTED")) {
      problems.push({
        kind: "requestfailed",
        text: `${request.method()} ${request.url()} ${reason}`,
      });
    }
  });
  page.on("response", (response) => {
    if (response.status() >= 400) {
      problems.push({
        kind: "http",
        text: `${response.status()} ${response.request().method()} ${response.url()}`,
      });
    }
  });
  return problems;
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** Authenticated call to the REST API, failing loudly on any non-2xx answer. */
export async function api<T>(
  request: APIRequestContext,
  method: Method,
  route: string,
  body?: unknown,
): Promise<T> {
  const response = await request.fetch(`/api/v1${route}`, {
    method,
    // A connection of its own each time. The server closes one that has been
    // idle for 5 s, and a kept one used again at that very moment is reset.
    headers: { authorization: `Bearer ${TOKEN}`, connection: "close" },
    data: body,
  });
  if (!response.ok()) {
    throw new Error(`${method} ${route} answered ${response.status()}: ${await response.text()}`);
  }
  return (response.status() === 204 ? undefined : await response.json()) as T;
}

/**
 * Put back settings read earlier. They are sent as the newest version: Flow
 * keeps what was changed since an older copy was read, so sent as they were they
 * would change nothing.
 */
export async function restoreSettings(
  request: APIRequestContext,
  before: Record<string, unknown>,
): Promise<void> {
  const { updated_at } = await api<{ updated_at: string }>(request, "GET", "/settings");
  await api(request, "PUT", "/settings", { ...before, updated_at });
}

interface ResearchSettings {
  selected_search_profile_id: string | null;
  fallback_enabled: boolean;
  [key: string]: unknown;
}

interface AppSettings {
  research: ResearchSettings;
  [key: string]: unknown;
}

/**
 * Configure the scripted model, the demo workspace and a local search profile,
 * and mark onboarding complete. The built-in DuckDuckGo fallback is switched off
 * so research runs only ever reach the stand-in search server.
 */
export async function seedConfiguration(
  request: APIRequestContext,
  workspacePath: string,
): Promise<void> {
  await api(request, "POST", "/providers", {
    id: "scripted",
    name: "Scripted model",
    kind: "ollama",
    base_url: LLM_BASE_URL,
    model: "fake-model",
  });
  await api(request, "POST", "/providers/scripted/test");
  await api(request, "POST", "/workspaces", {
    id: "demo",
    name: "demo",
    path: workspacePath,
    permission_mode: "supervised",
  });
  await api(request, "POST", "/search-profiles", {
    id: "local-searxng",
    name: "Local SearXNG",
    kind: "searxng",
    base_url: SEARCH_BASE_URL,
  });
  const settings = await api<AppSettings>(request, "GET", "/settings");
  await api(request, "PUT", "/settings", {
    ...settings,
    selected_provider_id: "scripted",
    selected_workspace_id: "demo",
    onboarding_completed: true,
    research: {
      ...settings.research,
      selected_search_profile_id: "local-searxng",
      fallback_enabled: false,
      // Runs go unattended; the web search choice is tested on its own (ADR-057).
      web_search: "auto",
    },
  });
}

/** Seed once per run: later spec files reuse what an earlier one configured. */
export async function ensureSeeded(
  request: APIRequestContext,
  workspacePath: string,
): Promise<void> {
  const providers = await api<{ id: string }[] | { providers: { id: string }[] }>(
    request,
    "GET",
    "/providers",
  );
  const list = Array.isArray(providers) ? providers : providers.providers;
  if (!list.some((provider) => provider.id === "scripted")) {
    await seedConfiguration(request, workspacePath);
  }
}

/** Code's "how the agent may act", in the composer. Its name ends in the mode it is in. */
export function agentMode(page: Page, mode?: string): Locator {
  const label = "How the agent may act: ";
  return page.getByRole("button", mode ? { name: label + mode, exact: true } : { name: label });
}

/** Choose how the agent may act: "Ask", "Plan", "Edit" or "Auto". */
export async function chooseAgentMode(page: Page, mode: string): Promise<void> {
  await agentMode(page).click();
  await page
    .getByRole("menu", { name: "How the agent may act" })
    .getByRole("menuitemradio", { name: new RegExp(`^${mode}`) })
    .click();
  await expect(agentMode(page, mode)).toBeVisible();
}

/**
 * Turn the composer's Think toggle on (ADR-036): a local model thinks only when
 * asked, and these seeds want a thinking block on screen to audit.
 */
export async function turnOnThinking(page: Page): Promise<void> {
  // The switch is in the composer's ＋ panel; while it is on, a Think chip
  // shows beside ＋. Exact: a starter idea on a new task can contain "Think".
  const chip = page.getByRole("button", { name: "Think", exact: true });
  const plus = page.getByRole("button", { name: "Add files and options" });
  await plus.waitFor();
  if ((await chip.getAttribute("aria-pressed").catch(() => null)) === "true") return;
  await plus.click();
  const toggle = page.getByRole("switch", { name: "Thinking" });
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Escape");
  await expect(chip).toHaveAttribute("aria-pressed", "true");
}

/**
 * Every section of Settings, by its address: the three specs that walk Settings
 * share it, so a new section cannot be left out of one of them. They check it
 * against the menu on screen (`expectEverySection`).
 */
export const SETTINGS_SECTIONS = [
  "providers",
  "workspaces",
  "permissions",
  "apps",
  "browser",
  "connectors",
  "research",
  "code-graph",
  "memory",
  "agent",
  "chat",
  "usage",
  "appearance",
  "shortcuts",
  "privacy",
  "desktop",
  "diagnostics",
  "audit",
  "about",
] as const;

/** With Settings open: its menu has as many sections as the list above. */
export async function expectEverySection(page: Page): Promise<void> {
  await expect(page.locator(".settings-nav button")).toHaveCount(SETTINGS_SECTIONS.length);
}

const OUTPUT_VIEWS = new Set(["Report", "Sources", "Canvas"]);

/**
 * Open a tab of the side panel -- Steps, Outputs, In use, and Code's Changes,
 * Files and Graph -- or one of Outputs' views (Report, Sources, Canvas),
 * opening the panel first when it is closed.
 */
export async function openPanelTab(page: Page, name: string): Promise<void> {
  const tabs = page.getByRole("tablist", { name: "Task details" });
  // Asked of the button, which waits for the page: right after a reload a panel
  // that is about to open again is not there yet, and a click would close it.
  const toggle = page.getByRole("button", { name: "Toggle the side panel" });
  if ((await toggle.getAttribute("aria-pressed")) !== "true") await toggle.click();
  const output = OUTPUT_VIEWS.has(name);
  await tabs.getByRole("tab", { name: new RegExp(`^${output ? "Outputs" : name}`) }).click();
  if (!output) return;
  // With one kind of output there are no views to choose: Outputs shows it.
  const views = page.getByRole("tablist", { name: "Outputs" });
  if (await views.isVisible().catch(() => false)) {
    await views.getByRole("tab", { name: new RegExp(`^${name}`) }).click();
  }
}

/** Send one prompt from the composer and wait until the run has finished. */
export async function sendPrompt(page: Page, text: string): Promise<void> {
  const box = page.locator("textarea.composer-input");
  await box.waitFor();
  await box.fill(text);
  await box.press("Enter");
}

export async function waitForRunToFinish(page: Page, timeout = 90_000): Promise<void> {
  await page
    .locator(".composer-stop")
    .waitFor({ state: "visible", timeout: 15_000 })
    .catch(() => undefined);
  await page.waitForFunction(() => !document.querySelector(".composer-stop"), null, { timeout });
}

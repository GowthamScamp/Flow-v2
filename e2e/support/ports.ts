/**
 * Loopback ports for the e2e servers, chosen away from the app's defaults. Set
 * E2E_PORT_BASE to run several parts of the suite at once, each with its own three.
 */
const BASE = Number(process.env.E2E_PORT_BASE ?? 8930);
export const BACKEND_PORT = BASE;
export const LLM_PORT = BASE + 1;
export const SEARCH_PORT = BASE + 2;

/** The launch token the backend is started with; the test bridge hands it to the renderer. */
export const TOKEN = "e2e-token";

/** The scripted model speaks Ollama's API, so its base URL has no path. */
export const LLM_BASE_URL = `http://127.0.0.1:${LLM_PORT}`;
export const SEARCH_BASE_URL = `http://127.0.0.1:${SEARCH_PORT}`;

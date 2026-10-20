/** Fixed loopback ports for the e2e servers. Chosen away from the app's defaults. */
export const BACKEND_PORT = 8930;
export const LLM_PORT = 8931;
export const SEARCH_PORT = 8932;

/** The launch token the backend is started with; the test bridge hands it to the renderer. */
export const TOKEN = "e2e-token";

/** The scripted model speaks Ollama's API, so its base URL has no path. */
export const LLM_BASE_URL = `http://127.0.0.1:${LLM_PORT}`;
export const SEARCH_BASE_URL = `http://127.0.0.1:${SEARCH_PORT}`;

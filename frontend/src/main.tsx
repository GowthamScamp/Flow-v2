import React from "react";
import ReactDOM from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import { AppProviders } from "./app/AppProviders";
import { BrowserNavigationProvider } from "./app/navigation";
import App from "./App";
import { WindowFrame } from "./components/TitleBar";
import { migrateLegacyStorage } from "./lib/storage/migrateLegacyStorage";
import { installRendererErrorHandlers } from "./app/recovery";
// Order matters: tokens and themes define the custom properties everything else
// resolves against; styles.css carries the Tailwind directives plus the semantic
// colour layer; the per-area sheets follow so they win over Tailwind utilities.
import "./styles/tokens.css";
import "./styles/themes.css";
import "./styles.css";
import "./styles/globals.css";
import "./styles/shell.css";
import "./styles/chat.css";
import "./styles/artifacts.css";
import "./styles/settings.css";
import "./styles/onboarding.css";
import "./styles/hub.css";

migrateLegacyStorage();
const removeErrorHandlers = installRendererErrorHandlers();
import.meta.hot?.dispose(removeErrorHandlers);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppProviders>
      <BrowserNavigationProvider>
        <WindowFrame>
          <App />
        </WindowFrame>
      </BrowserNavigationProvider>
    </AppProviders>
  </React.StrictMode>,
);

import React from "react";
import ReactDOM from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import { AppProviders } from "./app/AppProviders";
import { BrowserNavigationProvider } from "./app/navigation";
import App from "./App";
import { migrateLegacyStorage } from "./lib/storage/migrateLegacyStorage";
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

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppProviders>
      <BrowserNavigationProvider>
        <App />
      </BrowserNavigationProvider>
    </AppProviders>
  </React.StrictMode>,
);

import { Component, type ErrorInfo, type PropsWithChildren, type ReactNode } from "react";
import { FridayLogo } from "../components/brand/FridayLogo";

interface State {
  error: Error | null;
}

/**
 * Last-resort renderer failure boundary. Agent/backend failures are rendered in
 * their normal surfaces; this catches only unexpected React failures.
 */
export class ErrorBoundary extends Component<PropsWithChildren, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Avoid including application state or conversation content in diagnostics.
    console.error("open Friday renderer failed", error.name, info.componentStack);
  }

  private reset = (): void => {
    this.setState({ error: null });
    window.location.assign("/");
  };

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <main className="fatal-error" role="alert">
        <FridayLogo size={44} />
        <p className="eyebrow">Renderer recovery</p>
        <h1>open Friday hit an unexpected interface error</h1>
        <p>
          Your conversations remain in the local database. Reload the workbench; if the problem
          repeats, open diagnostics from the desktop recovery screen.
        </p>
        <details>
          <summary>Technical detail</summary>
          <code>{this.state.error.message || this.state.error.name}</code>
        </details>
        <button className="primary-action" onClick={this.reset}>
          Reload open Friday
        </button>
      </main>
    );
  }
}

import { Component, Fragment, type PropsWithChildren, type ReactNode } from "react";
import { FridayLogo } from "../components/brand/FridayLogo";
import { isChunkFailure, reportRendererFailure } from "./recovery";

interface State {
  error: Error | null;
  revision: number;
}

/**
 * Last-resort renderer failure boundary. Agent/backend failures are rendered in
 * their normal surfaces; this catches only unexpected React failures.
 */
export class ErrorBoundary extends Component<
  PropsWithChildren<{ panel?: boolean; name?: string }>,
  State
> {
  state: State = { error: null, revision: 0 };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  componentDidCatch(error: Error): void {
    reportRendererFailure(
      isChunkFailure(error) ? "chunk" : "component",
      error,
      this.props.name ?? "Application",
    );
  }

  private reset = (): void => {
    this.setState((state) => ({ error: null, revision: state.revision + 1 }));
  };

  render(): ReactNode {
    if (!this.state.error)
      return <Fragment key={this.state.revision}>{this.props.children}</Fragment>;
    if (this.props.panel) {
      const name = this.props.name ?? "panel";
      return (
        <section className="panel-error" role="alert">
          <h2>{name} could not be displayed</h2>
          <p>Your other panels remain available.</p>
          {!isChunkFailure(this.state.error) && <button onClick={this.reset}>Retry {name}</button>}
          <button onClick={() => window.location.reload()}>Reload workbench</button>
        </section>
      );
    }
    return (
      <main className="fatal-error" role="alert">
        <FridayLogo size={44} />
        <p className="eyebrow">Renderer recovery</p>
        <h1>open Friday hit an unexpected interface error</h1>
        <p>
          Your saved conversations remain in the local database. Reload the workbench; if the
          problem repeats, open diagnostics from the desktop recovery screen.
        </p>
        <button className="primary-action" onClick={() => window.location.reload()}>
          Reload open Friday
        </button>
      </main>
    );
  }
}

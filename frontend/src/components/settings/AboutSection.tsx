import { useState } from "react";
import { FileText, ScrollText } from "lucide-react";
import { APP_VERSION, COPYRIGHT } from "../../lib/legal";
import { FlowLogo } from "../brand/FlowLogo";
import { LicenseText } from "../LicenseText";

const FILE_NAME = { license: "agreement", notices: "third-party notices" } as const;

/**
 * Settings -> About & license (ADR-055): the version, the copyright, the End
 * User License Agreement in full, and where the third-party licences are.
 * Nothing here is saved, so the settings footer stays hidden.
 */
export function AboutSection() {
  const openLegal = window.flowDesktop?.openLegal;
  const [status, setStatus] = useState("");

  async function open(which: "license" | "notices") {
    if (!openLegal) return;
    setStatus("");
    const opened = await openLegal(which).catch(() => false);
    if (!opened) setStatus(`The ${FILE_NAME[which]} could not be opened.`);
  }

  return (
    <div className="settings-stack">
      <div className="settings-card about-identity">
        <FlowLogo size={28} />
        <div>
          <strong>Flow</strong>
          <span>Version {APP_VERSION}</span>
          <span>{COPYRIGHT}</span>
        </div>
      </div>

      <p className="about-lede">
        Flow is free to use, for personal, educational and commercial work, under the End User
        License Agreement below. Using Flow means you accept it.
      </p>

      <LicenseText />

      <div className="about-actions">
        {openLegal ? (
          <>
            <button type="button" className="secondary-action" onClick={() => void open("notices")}>
              <ScrollText aria-hidden size={14} />
              Open third-party notices
            </button>
            <button type="button" className="quiet-action" onClick={() => void open("license")}>
              <FileText aria-hidden size={14} />
              Open the agreement as a file
            </button>
          </>
        ) : (
          <p className="settings-hint">
            Flow includes open-source components under their own licences. Their texts are in
            THIRD_PARTY_NOTICES.txt, installed beside the app.
          </p>
        )}
      </div>
      <p className="settings-hint" role="status" aria-live="polite">
        {status}
      </p>
    </div>
  );
}

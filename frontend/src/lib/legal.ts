/**
 * Flow's End User License Agreement and version, for Settings -> About
 * (ADR-055). The text is the repository's one LICENSE.txt, bundled at build
 * time, so the app cannot show a different agreement from the installer's.
 */
import license from "virtual:flow-license";
import { version } from "../../package.json";

export const LICENSE_TEXT: string = license;
export const APP_VERSION: string = version;
export const COPYRIGHT = "Copyright (c) 2026 Gowtham S. All rights reserved.";

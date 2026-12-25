/**
 * Flow's license (MIT) and version, for Settings -> About. The text is the
 * repository's one LICENSE.txt, bundled at build time, so the app cannot show
 * a different license from the one it ships with.
 */
import license from "virtual:flow-license";
import { version } from "../../package.json";

export const LICENSE_TEXT: string = license;
export const APP_VERSION: string = version;
export const COPYRIGHT = "Copyright (c) 2026 Gowtham S";

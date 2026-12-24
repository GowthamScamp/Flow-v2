/**
 * Whether a workspace path looks like a file holding credentials, so its text
 * is not copied anywhere else. The same rule as the server's
 * (backend/app/sandbox/protected.py, `is_secret_path`); secretFiles.test.ts
 * reads that file and fails when the lists differ.
 */
const NAMES = new Set([
  ".dockercfg",
  ".env",
  ".envrc",
  ".git-credentials",
  ".htpasswd",
  ".netrc",
  ".npmrc",
  ".pgpass",
  ".pypirc",
  "credentials.json",
  "id_dsa",
  "id_ecdsa",
  "id_ed25519",
  "id_rsa",
  "secrets.json",
  "secrets.toml",
  "secrets.yaml",
  "secrets.yml",
  "terraform.tfvars",
]);
const SUFFIXES = [".env", ".jks", ".key", ".keystore", ".p12", ".pem", ".pfx", ".ppk"];
const FOLDERS = new Set([".aws", ".azure", ".gnupg", ".kube", ".ssh"]);
/** Templates for a `.env` file, written to be read and committed. */
const TEMPLATES = new Set([
  ".env.defaults",
  ".env.dist",
  ".env.example",
  ".env.sample",
  ".env.template",
]);

export function isSecretPath(path: string): boolean {
  const parts = path
    .replaceAll("\\", "/")
    .split("/")
    .filter(Boolean)
    .map((part) => part.replace(/[ .]+$/, "").toLowerCase());
  const name = parts.pop();
  if (!name || TEMPLATES.has(name)) return false;
  return (
    NAMES.has(name) ||
    name.startsWith(".env.") ||
    SUFFIXES.some((suffix) => name.endsWith(suffix)) ||
    parts.some((part) => FOLDERS.has(part))
  );
}

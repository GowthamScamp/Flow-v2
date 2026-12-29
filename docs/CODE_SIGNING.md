# Signing Flow for Windows

Unsigned, Flow's installer shows Windows' "unknown publisher" warning, and SmartScreen may block it. Signing names you as
the publisher and lets SmartScreen build a reputation for the app. This page says which certificate to buy and how to
build a signed release. Buying it is yours to do; everything else is ready.

Checked 2026-11-09. Prices and rules change, so confirm them at checkout.

## What changed, and what that rules out

- **Since June 2023** a code-signing key must live on certified hardware: a USB token or a cloud HSM. Certificate
  authorities no longer issue a `.pfx` file, so the old route (`WINDOWS_CSC_LINK` in CI) works only with a certificate
  bought before then.
- **Azure Artifact Signing** (formerly Trusted Signing), Microsoft's cheapest route, accepts individual developers only in
  the United States and Canada. It is not open to an individual in India
  ([Microsoft's quickstart](https://learn.microsoft.com/azure/artifact-signing/quickstart)).
- **EV certificates** no longer skip SmartScreen's reputation check, so the cheaper standard (OV) certificate is the
  sensible buy for one developer.

## Recommended: Certum Standard Code Signing in the cloud

Sold to individuals, with the key in Certum's cloud HSM and no hardware to post to India. The SimplySign Desktop app acts
as a virtual token, and the certificate then appears in the Windows certificate store, where the build finds it.

- **Price:** about €109–169 a year, depending on the term and the reseller
  ([Certum shop](https://shop.certum.eu/standard-code-signing-in-the-cloud.html)). Certum shortened certificate terms
  from March 2026, so multi-year discounts may no longer apply.
- **Validation:** identity documents for an individual. The publisher name in Windows' prompt will be the name on them.
- **Alternatives** on the same model: SSL.com (eSigner), Sectigo or DigiCert (KeyLocker), and any USB-token certificate.
  The build below works with any certificate that Windows can see in its certificate store.

## Building a signed release

On your own Windows PC, after the certificate is issued and SimplySign Desktop is installed and signed in:

1. Find the certificate's thumbprint: `certmgr.msc` → Personal → Certificates → your certificate → Details → Thumbprint.
2. In a terminal in the repository:

   ```bat
   set FLOW_SIGN_CERT_SHA1=<the thumbprint>
   npm --prefix desktop run dist:win:signed
   ```

   Optional: `FLOW_SIGN_TIMESTAMP_URL` (default `http://time.certum.pl`) and `FLOW_SIGN_PUBLISHER` (default `Gowtham S`,
   which must match the certificate's subject).

`desktop/scripts/signing.mjs` hands electron-builder the thumbprint, so `signtool` asks the token to sign. Each file is
SHA-256 signed and timestamped, so signatures outlive the certificate. Then it checks the installer, the portable build
and `Flow.exe` with `Get-AuthenticodeSignature`, and fails unless every signature is valid and names the expected
publisher. Without a thumbprint it refuses to run rather than build unsigned. The plain `dist:win` stays unsigned for
local testing.

No secret is stored anywhere: the thumbprint is public, and the key never leaves Certum's HSM.

## CI

Hosted CI (`.github/workflows/build-windows.yml`) still signs tag builds with a `.pfx` in `WINDOWS_CSC_LINK`, for a
legacy certificate. Without that secret, `WINDOWS_CSC_KEY_PASSWORD` and `WINDOWS_SIGNING_SUBJECT`, a `v*` tag fails
on purpose, so do not push one before then; pull requests and `main` build unsigned packages. A cloud certificate needs SimplySign signed in interactively, so it cannot sign on a hosted runner.
Build releases on your PC with `dist:win:signed`, or move to a CA whose cloud service offers a CI tool (SSL.com's
CodeSignTool, for example) and add it to the workflow then.

## After the first signed release

SmartScreen may still warn for the first downloads while reputation builds. That fades as people install it. Submitting
the installer to Microsoft ([Security Intelligence submission](https://www.microsoft.com/wdsi/filesubmission)) can speed
this up.

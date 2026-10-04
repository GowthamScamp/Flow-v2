/** Secret-safe native logging, including arbitrary stderr chunk boundaries. */
const { StringDecoder } = require("node:string_decoder");

function redactText(value, knownSecrets = []) {
  let text = String(value);
  for (const secret of [...knownSecrets]
    .filter((item) => item && item.length >= 8)
    .sort((a, b) => b.length - a.length)) {
    text = text.split(secret).join("[REDACTED]");
  }
  return text
    .replace(/\bBearer\s+[A-Za-z0-9._~+/=-]+/gi, "Bearer [REDACTED]")
    .replace(/\b(?:sk|tvly|ghp|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{8,}/gi, "[REDACTED]")
    .replace(
      /(\b(?:api[_-]?key|token|access[_-]?token|refresh[_-]?token|password|passwd|client[_-]?secret)['"]?\s*[:=]\s*)['"]?[^\s,'"}]+/gi,
      "$1[REDACTED]",
    )
    .replace(/(https?:\/\/)[^/@:\s]+:[^/@\s]+@/gi, "$1[REDACTED]@")
    .replace(
      /(\b(?:authorization|proxy-authorization|cookie|set-cookie)['"]?\s*[:=]\s*)[^\r\n]+/gim,
      "$1[REDACTED]",
    );
}

function createRedactedLineWriter(emit, { maxChars = 65_536, knownSecrets = () => [] } = {}) {
  const decoder = new StringDecoder("utf8");
  let pending = "";
  let oversized = false;
  function consume(text) {
    const segments = text.split("\n");
    for (let index = 0; index < segments.length; index += 1) {
      if (!oversized) {
        if (pending.length + segments[index].length > maxChars) {
          pending = "";
          oversized = true;
        } else pending += segments[index];
      }
      if (index < segments.length - 1) {
        emit(
          oversized
            ? "[discarded oversized backend log line]"
            : redactText(pending.replace(/\r$/, ""), knownSecrets()),
        );
        pending = "";
        oversized = false;
      }
    }
  }
  return {
    write(chunk) {
      consume(decoder.write(chunk));
    },
    end() {
      consume(decoder.end());
      if (oversized) emit("[discarded oversized backend log line]");
      else if (pending) emit(redactText(pending, knownSecrets()));
      pending = "";
      oversized = false;
    },
  };
}

module.exports = { redactText, createRedactedLineWriter };

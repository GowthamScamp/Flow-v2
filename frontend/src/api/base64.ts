/**
 * Base64 for file uploads, without blowing the call stack.
 *
 * `String.fromCharCode(...bytes)` on a multi-megabyte array exceeds the
 * argument limit and throws, so the bytes are walked in chunks. Shared by the
 * library panel and the composer so a file uploaded from either arrives
 * encoded the same way.
 */
export function toBase64(bytes: Uint8Array): string {
  let binary = "";
  const step = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += step) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + step));
  }
  return btoa(binary);
}

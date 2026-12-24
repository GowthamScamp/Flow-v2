"use strict";

/**
 * The backend's port, kept from one launch to the next.
 *
 * The page's address includes the port, and a browser profile stores what a
 * page remembers per address. With a new port on every launch, everything the
 * window kept -- unsent drafts, the open task, panel sizes, the theme painted
 * before the app loads -- was gone each time Flow started. So the first launch
 * picks a port and later ones ask for the same one.
 *
 * It is picked below the range systems hand out for outgoing connections, so
 * another program rarely has it. When one does, this launch uses a different
 * port and the next tries the remembered one again; taken twice in a row, the
 * new one is kept.
 */

const net = require("node:net");
const crypto = require("node:crypto");

const FIRST_PORT = 21_000;
const LAST_PORT = 29_999;
const TRIES = 20;

/** Whether this computer can listen on `port` right now, on loopback only. */
function portIsFree(port) {
  return new Promise((resolve) => {
    const probe = net.createServer();
    probe.once("error", () => resolve(false));
    probe.listen({ port, host: "127.0.0.1", exclusive: true }, () => {
      probe.close(() => resolve(true));
    });
  });
}

function validPort(value) {
  return Number.isInteger(value) && value >= 1_024 && value <= 65_535;
}

/**
 * The port to ask the backend for; 0 lets the system choose.
 *
 * @param {{
 *   read: () => { port?: unknown, portMissed?: unknown },
 *   remember: (state: { port?: number, portMissed: boolean }) => void,
 *   isFree?: (port: number) => Promise<boolean>,
 *   random?: (min: number, max: number) => number,
 * }} options
 * @returns {Promise<number>}
 */
async function choosePort({ read, remember, isFree = portIsFree, random = crypto.randomInt }) {
  const saved = read();
  const known = validPort(saved.port) ? saved.port : null;
  if (known !== null && (await isFree(known))) {
    if (saved.portMissed) remember({ portMissed: false });
    return known;
  }
  for (let attempt = 0; attempt < TRIES; attempt += 1) {
    const candidate = random(FIRST_PORT, LAST_PORT + 1);
    if (candidate === known || !(await isFree(candidate))) continue;
    if (known !== null && !saved.portMissed) remember({ portMissed: true });
    else remember({ port: candidate, portMissed: false });
    return candidate;
  }
  return 0;
}

module.exports = { choosePort, portIsFree };

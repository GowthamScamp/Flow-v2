"use strict";

/**
 * The indicator's only abilities: show the app and the stop key it is told,
 * and send Stop. Its page runs no script of its own.
 */

const { ipcRenderer } = require("electron");

window.addEventListener("DOMContentLoaded", () => {
  const app = document.getElementById("app");
  const key = document.getElementById("key");
  const stop = document.getElementById("stop");
  ipcRenderer.on("indicator:update", (_event, update) => {
    if (!update || typeof update !== "object") return;
    if (app && typeof update.app === "string") app.textContent = update.app;
    if (key && typeof update.key === "string") key.textContent = update.key;
  });
  if (stop) {
    stop.addEventListener("click", () => ipcRenderer.send("indicator:stop"));
  }
});

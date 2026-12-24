/** How the last test of a model or a search service went, in words. */
export const HEALTH_LABEL: Record<"unknown" | "healthy" | "unhealthy", string> = {
  unknown: "Not tested",
  healthy: "Working",
  unhealthy: "Not working",
};

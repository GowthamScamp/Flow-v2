/**
 * Compile-time conformance between the hand-written client types and the
 * generated backend contract.
 *
 * `generated.ts` is produced from FastAPI's own OpenAPI schema by
 * `npm run generate:api`, and the release gate already re-runs that and demands a
 * byte-identical result — so backend *schema* drift is caught. But nothing linked
 * the generated contract to `types.ts`, which is what `client.ts` actually uses.
 * A backend field rename therefore regenerated cleanly, type-checked cleanly, and
 * failed at runtime in the packaged app. These assertions close that gap: drift
 * now fails `tsc -b --noEmit`, which runs in the same gate.
 *
 * Two properties are asserted per pair:
 *
 * 1. **No orphan fields.** Every property in the hand-written type exists in the
 *    contract. This catches a rename, a removal, or a typo.
 * 2. **Compatible overlapping types**, in the direction that can actually break:
 *    a payload we *send* must be assignable to what the server accepts; a payload
 *    we *receive* must be assignable to what we claim to handle. Asserting both
 *    directions on every shape would flag differences that cannot cause a bug.
 *
 * `undefined` is stripped from both sides before comparing, so optionality never
 * registers as drift. It otherwise would, constantly and meaninglessly: FastAPI
 * emits a field with a server-side default as *required* in the schema
 * (`clear_api_key: boolean`) while the client rightly declares it optional
 * (`clear_api_key?: boolean`). Comparing those raw reports drift on every
 * defaulted field, which would train everyone to ignore this file.
 *
 * This module intentionally exports only types; it contributes no runtime code.
 */
import type { components } from "./generated";
import type {
  AccessGrant,
  AppSettings,
  Blocklist,
  McpDiscovery,
  McpReviewInput,
  McpServer,
  McpServerCreateInput,
  McpServerUpdateInput,
  McpSignIn,
  Connector,
  ConnectorSignIn,
  ConnectorUpdateInput,
  CodeGraphDetails,
  CodeGraphEdgeDetails,
  CodeGraphImpact,
  CodeGraphInsights,
  CodeGraphModule,
  CodeGraphOverview,
  CodeGraphStatus,
  CodeGraphView,
  GraphNodeRef,
  PermissionCapability,
  ProviderProfileCreateInput,
  ProviderProfileUpdateInput,
  SearchProfile,
  SearchProfileCreateInput,
  SearchProfileTestResult,
  SearchProfileUpdateInput,
  UsageTotals,
  UsageReport,
  UsageSummary,
  ModelCallRecord,
} from "./types";

type Schemas = components["schemas"];

export type _UsageTotals = Assert<ConformsAsResponse<Schemas["UsageTotals"], UsageTotals>>;
export type _UsageReport = Assert<ConformsAsResponse<Schemas["UsageReport"], UsageReport>>;
export type _ModelCallRecord = Assert<
  ConformsAsResponse<Schemas["ModelCallRecord"], ModelCallRecord>
>;
export type _UsageSummary = Assert<ConformsAsResponse<Schemas["UsageSummary"], UsageSummary>>;

/** Fails to resolve unless `T` is exactly `true`, which is what makes this a test. */
export type Assert<T extends true> = T;

/** Optionality is not drift — only the underlying value type is compared. */
type Defined<T> = Exclude<T, undefined>;

/**
 * Strip optionality recursively, so the rule above holds at every depth.
 *
 * Nested shapes need this as much as top-level ones, and for the same reason:
 * `SearchProfilePublic.api_key_masked` is `str | None = None` on the backend, so
 * OpenAPI marks it not-required — yet `from_profile` always sets it and Pydantic
 * always serializes it, so it is never actually absent. Comparing the nested
 * object structurally would report that as drift.
 */
type Loosen<T> = LoosenDefined<Defined<T>>;

type LoosenDefined<T> = T extends (...args: never[]) => unknown
  ? T
  : T extends object
    ? { [K in keyof T]-?: Loosen<T[K]> }
    : T;

/** Hand-written properties the backend contract does not declare. */
export type OrphanFields<Contract, Hand> = Exclude<keyof Hand, keyof Contract>;

/**
 * Names of shared properties whose types are incompatible, `never` when clean.
 *
 * Naming the fields rather than yielding a bare `false` is what makes a failure
 * actionable — the compiler error says which field drifted.
 */
export type SendableFields<Contract, Hand> = {
  [K in keyof Hand & keyof Contract]-?: Loosen<Hand[K]> extends Loosen<Contract[K]> ? never : K;
}[keyof Hand & keyof Contract];

export type ReceivableFields<Contract, Hand> = {
  [K in keyof Hand & keyof Contract]-?: Loosen<Contract[K]> extends Loosen<Hand[K]> ? never : K;
}[keyof Hand & keyof Contract];

type Verdict<Orphans, Mismatches> = [Orphans] extends [never]
  ? [Mismatches] extends [never]
    ? true
    : { drift: "field type no longer matches the backend contract"; fields: Mismatches }
  : { drift: "field is absent from the backend contract"; fields: Orphans };

/** For payloads the client sends: what we build must be something the server accepts. */
export type ConformsAsRequest<Contract, Hand, Ignore extends keyof Hand = never> = Verdict<
  Exclude<OrphanFields<Contract, Hand>, Ignore>,
  Exclude<SendableFields<Contract, Hand>, Ignore>
>;

/**
 * For payloads the client reads: what the server returns must fit our declared type.
 *
 * `Ignore` names fields whose contract type is provably weaker than reality — see
 * `_AppSettings` for the only current case and why. Exclusions are spelled out at
 * the use site so they stay visible instead of being quietly absorbed.
 */
export type ConformsAsResponse<Contract, Hand, Ignore extends keyof Hand = never> = Verdict<
  Exclude<OrphanFields<Contract, Hand>, Ignore>,
  Exclude<ReceivableFields<Contract, Hand>, Ignore>
>;

// `Assert` is applied at each use site, not inside the helpers. Inside a generic
// the conditional stays deferred and TypeScript rejects it against the `true`
// constraint before it ever sees a concrete pair.

// ---------------------------------------------------------------------------
// Sent: what Settings posts when creating or editing a provider or search profile.
// ---------------------------------------------------------------------------
export type _ProviderProfileCreate = Assert<
  ConformsAsRequest<Schemas["ProviderProfileCreate"], ProviderProfileCreateInput>
>;
export type _ProviderProfileUpdate = Assert<
  ConformsAsRequest<Schemas["ProviderProfileUpdate"], ProviderProfileUpdateInput>
>;
export type _SearchProfileCreate = Assert<
  ConformsAsRequest<Schemas["SearchProfileCreate"], SearchProfileCreateInput>
>;
export type _SearchProfileUpdate = Assert<
  ConformsAsRequest<Schemas["SearchProfileUpdate"], SearchProfileUpdateInput>
>;

// ---------------------------------------------------------------------------
// Received: read back on every settings load.
// ---------------------------------------------------------------------------
export type _SearchProfile = Assert<
  ConformsAsResponse<Schemas["SearchProfilePublic"], SearchProfile>
>;
export type _SearchProfileTestResult = Assert<
  ConformsAsResponse<Schemas["SearchProfileTestResult"], SearchProfileTestResult>
>;

/**
 * Checked in the read direction, which is the one that matters here.
 *
 * Settings is loaded, edited, and echoed back, so this shape travels both ways.
 * The contract pins `schema_version` to the literal `1`; the client widens it to
 * `number`, which is the right call for a value it only ever round-trips. The
 * cost of that choice, stated plainly: a backend schema-version bump will not
 * break this build.
 *
 * `permissions` is excluded because the contract is weaker than the backend
 * genuinely is, and cannot be strengthened. `PermissionSettings.defaults` is a
 * `dict[PermissionCapability, PermissionDecision]` whose `fill_missing_capabilities`
 * validator guarantees every capability is present — but JSON Schema has no way to
 * say "keys are drawn from this enum", so it degrades to an open index signature.
 * The client's exact `PermissionMap` is the accurate type; the contract simply
 * cannot carry it. The decision *values* are still checked, immediately below.
 */
export type _AppSettings = Assert<
  ConformsAsResponse<Schemas["AppSettings-Output"], AppSettings, "permissions">
>;

// Work's apps (3.0): Settings → Access and Extensions.
export type _AccessGrant = Assert<ConformsAsResponse<Schemas["AccessGrantRecord"], AccessGrant>>;
export type _Blocklist = Assert<ConformsAsResponse<Schemas["Blocklist"], Blocklist>>;
export type _McpServer = Assert<ConformsAsResponse<Schemas["McpServerView"], McpServer>>;
export type _McpServerCreate = Assert<
  ConformsAsRequest<Schemas["McpServerCreate"], McpServerCreateInput>
>;
export type _McpServerUpdate = Assert<
  ConformsAsRequest<Schemas["McpServerUpdate"], McpServerUpdateInput>
>;
export type _McpDiscovery = Assert<ConformsAsResponse<Schemas["McpDiscovery"], McpDiscovery>>;
export type _McpReview = Assert<ConformsAsRequest<Schemas["McpReviewAccept"], McpReviewInput>>;
export type _McpSignIn = Assert<ConformsAsResponse<Schemas["McpSignIn"], McpSignIn>>;
export type _Connector = Assert<ConformsAsResponse<Schemas["ConnectorView"], Connector>>;
export type _ConnectorUpdate = Assert<
  ConformsAsRequest<Schemas["ConnectorUpdate"], ConnectorUpdateInput>
>;
export type _ConnectorSignIn = Assert<
  ConformsAsResponse<Schemas["ConnectorSignIn"], ConnectorSignIn>
>;

/** Recovers the part of `permissions` the contract *can* express: the decisions. */
export type _PermissionDecisions = Assert<
  [
    Exclude<
      NonNullable<Schemas["PermissionSettings"]["defaults"]>[string],
      AppSettings["permissions"]["defaults"][PermissionCapability]
    >,
  ] extends [never]
    ? true
    : false
>;

// ---------------------------------------------------------------------------
// The code map. Bound here because the renderer consumes this structurally --
// it positions, sizes and colours nodes from these fields, so a backend rename
// would not fail loudly, it would silently draw nothing.
// ---------------------------------------------------------------------------
export type _CodeGraphStatus = Assert<
  ConformsAsResponse<Schemas["CodeGraphStatus"], CodeGraphStatus>
>;
export type _CodeGraphView = Assert<ConformsAsResponse<Schemas["CodeGraphView"], CodeGraphView>>;
export type _GraphNodeRef = Assert<ConformsAsResponse<Schemas["GraphNodeRef"], GraphNodeRef>>;
export type _CodeGraphDetails = Assert<
  ConformsAsResponse<Schemas["CodeGraphDetails"], CodeGraphDetails>
>;
export type _CodeGraphImpact = Assert<
  ConformsAsResponse<Schemas["CodeGraphImpact"], CodeGraphImpact>
>;
export type _CodeGraphInsights = Assert<
  ConformsAsResponse<Schemas["CodeGraphInsights"], CodeGraphInsights>
>;
export type _CodeGraphOverview = Assert<
  ConformsAsResponse<Schemas["CodeGraphOverview"], CodeGraphOverview>
>;
export type _CodeGraphModule = Assert<
  ConformsAsResponse<Schemas["CodeGraphModule"], CodeGraphModule>
>;
export type _CodeGraphEdgeDetails = Assert<
  ConformsAsResponse<Schemas["CodeGraphEdgeDetails"], CodeGraphEdgeDetails>
>;

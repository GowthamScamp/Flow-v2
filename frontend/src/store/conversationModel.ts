import { create } from "zustand";
import type { ConversationSettings, PermissionMode, ProviderProfile } from "../api/types";

/**
 * What the composer needs to know about the conversation's model for the Think
 * toggle (ADR-036): whether thinking can be switched at all, and the choice.
 * The workbench, which knows the conversation's binding, keeps it current.
 */
interface ConversationModelState {
  /** A local model that can think and can also be told not to. */
  canThink: boolean;
  /** The conversation runs on this computer (Ollama): it costs nothing. */
  local: boolean;
  /** The conversation's own settings, kept whole: a save replaces them all. */
  settings: ConversationSettings | null;
  /** The default when the conversation has no preference. */
  thinkByDefault: boolean;
  /** Chosen before the conversation exists; sent when it is created. */
  pendingThinking: boolean | null;
  /** How the agent may act in a Code session not created yet; sent with it. */
  pendingPermission: PermissionMode | null;
  update: (patch: Partial<Omit<ConversationModelState, "update">>) => void;
}

export const useConversationModel = create<ConversationModelState>((set) => ({
  canThink: false,
  local: false,
  settings: null,
  thinkByDefault: false,
  pendingThinking: null,
  pendingPermission: null,
  update: (patch) => set(patch),
}));

/** Ollama, reports thinking, and accepts being told not to (ADR-036). */
export function canSwitchThinking(provider: ProviderProfile | undefined): boolean {
  if (provider?.kind !== "ollama") return false;
  const capabilities = provider.capabilities;
  if (!capabilities?.reasoning || capabilities.reasoning_mandatory) return false;
  const efforts = capabilities.reasoning_efforts;
  return !efforts || efforts.includes("none");
}

/** Whether thinking is on for this conversation, after its preference. */
export function thinkingOn(state: ConversationModelState, hasSession: boolean): boolean {
  const chosen = hasSession ? state.settings?.thinking : state.pendingThinking;
  return chosen ?? state.thinkByDefault;
}

/** The approval mode picked before a Code session's first message, if one was. */
export function permissionForNewConversation(mode: string): { permission_mode?: PermissionMode } {
  const pending = useConversationModel.getState().pendingPermission;
  return mode === "coding" && pending !== null ? { permission_mode: pending } : {};
}

/** Settings for a conversation about to be created, if the toggle was used. */
export function settingsForNewConversation(): ConversationSettings | undefined {
  const pending = useConversationModel.getState().pendingThinking;
  return pending === null ? undefined : { thinking: pending };
}

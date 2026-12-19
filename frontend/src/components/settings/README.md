# frontend/src/components/settings

The sections of Settings. `../SettingsView.tsx` lays them out, and `../settingsSections.ts`
lists their routes.

| File                                       | Section                                                                 |
| ------------------------------------------ | ----------------------------------------------------------------------- |
| `LocalModelSection.tsx`                    | How Flow runs a model on this computer with Ollama                      |
| `PermissionSection.tsx`                    | Permissions and sandbox                                                 |
| `ResearchSection.tsx`                      | Search and research: profiles, the fallback, source rules               |
| `CodeGraphSection.tsx`                     | The code graph                                                          |
| `ChatSection.tsx`                          | Instructions & presets: standing instructions, presets, titles, imports |
| `WorkspaceSection.tsx`                     | Project folders and the active one                                      |
| `LimitSection.tsx`                         | Agent ceilings: turns, context, output, retries                         |
| `UsageSection.tsx`, `PricingOverrides.tsx` | Usage by mode, local and API apart, and API prices                      |
| `AppearanceSection.tsx`                    | Theme, scale and keyboard shortcuts                                     |
| `PrivacySection.tsx`                       | History and audit retention, and the memory store                       |
| `DesktopSection.tsx`                       | Desktop behaviour and diagnostics                                       |
| `AuditSection.tsx`                         | The audit log, one readable line per record                             |
| `AboutSection.tsx`                         | Version, copyright, the licence agreement and third-party notices       |
| `rows.tsx`                                 | The shared row controls every section uses                              |

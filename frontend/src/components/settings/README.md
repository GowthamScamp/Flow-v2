# frontend/src/components/settings

The sections of Settings. `../SettingsView.tsx` lays them out and saves them, and
`../settingsSections.ts` lists their routes.

Every section edits the one draft `SettingsView` holds, and each change saves by itself. The
settings are saved whole, so an edit is always replayed onto the newest copy
(`../../lib/mergeSettings.ts`) rather than sent from an old one. A value the backend would refuse is
held in its row and says why, so it cannot stop the other settings from saving.

| File                                                                        | Section                                                                      |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| `LocalModelSection.tsx`                                                     | How Flow runs a model on this computer with Ollama                           |
| `PermissionSection.tsx`                                                     | Permissions and sandbox                                                      |
| `ResearchSection.tsx`                                                       | Search and research: profiles, the fallback, source rules                    |
| `CodeGraphSection.tsx`                                                      | The code graph                                                               |
| `ChatSection.tsx`                                                           | Instructions & presets: standing instructions, presets, titles, imports      |
| `WorkspaceSection.tsx`                                                      | Project folders and the active one                                           |
| `LimitSection.tsx`                                                          | Agent ceilings: turns, context, output, retries                              |
| `UsageSection.tsx`, `PricingOverrides.tsx`                                  | Usage by mode, local and API apart, and API prices                           |
| `AppearanceSection.tsx`                                                     | Theme, text size and keyboard shortcuts                                      |
| `PrivacySection.tsx`                                                        | History and audit retention, and Memory                                      |
| `DesktopSection.tsx`                                                        | Desktop behaviour, the data folder and diagnostics                           |
| `AuditSection.tsx`                                                          | The audit log, one readable line per record                                  |
| `AboutSection.tsx`                                                          | Version, copyright, the licence (MIT) and third-party notices                |
| `McpSection.tsx`, `McpAddServer.tsx`, `McpReview.tsx`, `ConnectorsList.tsx` | Apps & connectors: MCP servers, and the built-in Outlook and Teams           |
| `SkillsList.tsx`                                                            | The installed skills, and why one could not be read                          |
| `AppsSection.tsx`                                                           | Apps and Browser: computer use, Flow's browser, kept grants and blocked apps |
| `StopKeyRow.tsx`                                                            | The stop key, and which combinations are allowed                             |
| `rows.tsx`                                                                  | The shared row controls: they hold back what cannot be saved                 |

Tests: `npm --prefix frontend test -- src/components/settings/`

[Up: frontend/src/components](../README.md) · [Using Flow: settings](../../../../docs/USING_FLOW.md#settings)

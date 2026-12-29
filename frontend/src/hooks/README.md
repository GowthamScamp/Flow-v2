# frontend/src/hooks

React hooks that more than one component uses.

| Hook                     | What it does                                                                                                                             |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `useFocusOnMount.ts`     | Focuses a control that the user just opened                                                                                              |
| `useFocusTrap.ts`        | Keeps keyboard focus inside a dialog or panel; Escape closes it                                                                          |
| `useMediaQuery.ts`       | Whether a media query matches                                                                                                            |
| `useModelCheck.ts`       | Checks that a model answers (starting Ollama first when allowed), then reloads                                                           |
| `useNarrowerThan.ts`     | Whether an element is narrower than a width                                                                                              |
| `useSavedFiles.ts`       | A toast with "Show in folder" when an export or a download has been saved (desktop only)                                                 |
| `useScrollGutter.ts`     | Publishes a scroller's gutter width, so the answer column lines up with the chat box                                                     |
| `useAttachmentImage.ts`  | An attachment's image as an address the page can show, fetched with the launch token                                                     |
| `useDarkTheme.ts`        | Whether the page is dark now, for what a stylesheet does not colour                                                                      |
| `useRunNotifications.ts` | The one notifier for every task: a system notification while Flow is in the background, a toast with Open while another task is in front |

Tests: `npm --prefix frontend test -- src/hooks/`

[Up: frontend/src](../README.md)

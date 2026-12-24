# frontend/src/hooks

| Hook                     | What it does                                                                                                                             |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `useFocusOnMount.ts`     | Focuses a control that the user just opened                                                                                              |
| `useFocusTrap.ts`        | Keeps keyboard focus inside a dialog or panel; Escape closes it                                                                          |
| `useMediaQuery.ts`       | Whether a media query matches                                                                                                            |
| `useModelCheck.ts`       | Checks that a model answers (starting Ollama first when allowed), then reloads                                                           |
| `useNarrowerThan.ts`     | Whether an element is narrower than a width                                                                                              |
| `useSavedFiles.ts`       | A toast with "Show in folder" when an export or a download has been saved (desktop only)                                                 |
| `useScrollGutter.ts`     | Publishes a scroller's gutter width, so the answer column lines up with the chat box                                                     |
| `useRunNotifications.ts` | The one notifier for every task: a system notification while Flow is in the background, a toast with Open while another task is in front |

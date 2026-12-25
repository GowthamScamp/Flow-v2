import { act, fireEvent } from "@testing-library/react";

/** Let what a key started (a request, the list it reloads, the focus) finish. */
const settle = () => act(() => new Promise((done) => setTimeout(done, 5)));

/**
 * Press Enter or Space the way a browser does: on whatever has the focus at
 * that moment and, while the key is held, again and again. jsdom sends the key
 * but not the click a button makes of it, so a test that only clicks never
 * sees where the second one lands.
 */
export async function press(key: "Enter" | " ", { repeats = 0 } = {}): Promise<void> {
  let down: Element | null = null;
  for (let time = 0; time <= repeats; time += 1) {
    const on = document.activeElement ?? document.body;
    const allowed = fireEvent.keyDown(on, { key, repeat: time > 0 });
    if (allowed && on instanceof HTMLButtonElement) {
      if (key === "Enter") fireEvent.click(on);
      else if (time === 0) down = on;
    }
    await settle();
  }
  const on = document.activeElement ?? document.body;
  fireEvent.keyUp(on, { key });
  // Space clicks when it is let go, and only where it was pressed.
  if (down && down === on) fireEvent.click(down);
  await settle();
}

/** Click as the mouse does: the press comes first, and takes the focus along. */
export function clickWithMouse(control: HTMLElement): void {
  fireEvent.pointerDown(control);
  control.focus();
  fireEvent.click(control);
}

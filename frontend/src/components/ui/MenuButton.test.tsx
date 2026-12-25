import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { MenuButton, type MenuChoice } from "./MenuButton";

type Fruit = "apple" | "banana" | "cherry";

const CHOICES: MenuChoice<Fruit>[] = [
  { value: "apple", label: "Apple", hint: "Crisp" },
  { value: "banana", label: "Banana", hint: "Soft" },
  { value: "cherry", label: "Cherry", hint: "Small" },
];

function Harness({ onChange }: { onChange?: (value: Fruit) => void }) {
  const [value, setValue] = useState<Fruit>("banana");
  return (
    <MenuButton
      label="Fruit"
      value={value}
      choices={CHOICES}
      onChange={(next) => {
        setValue(next);
        onChange?.(next);
      }}
    />
  );
}

/** A key pressed where focus is, as a person would press it. */
function press(init: { key: string }): void {
  fireEvent.keyDown(document.activeElement ?? document.body, init);
}

describe("MenuButton", () => {
  it("names its choice and lists each with what it does, the current one checked", () => {
    render(<Harness />);
    const button = screen.getByRole("button", { name: "Fruit: Banana" });
    expect(button).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(button);

    expect(button).toHaveAttribute("aria-expanded", "true");
    const items = screen.getAllByRole("menuitemradio");
    expect(items.map((item) => item.textContent)).toEqual([
      "AppleCrisp",
      "BananaSoft",
      "CherrySmall",
    ]);
    expect(items[1]).toHaveAttribute("aria-checked", "true");
    expect(items[1]).toHaveFocus();
  });

  it("moves with the arrows, picks with Enter and gives focus back", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const button = screen.getByRole("button", { name: "Fruit: Banana" });

    fireEvent.keyDown(button, { key: "ArrowDown" });
    expect(screen.getByRole("menu", { name: "Fruit" })).toBeInTheDocument();
    press({ key: "ArrowDown" });
    expect(screen.getAllByRole("menuitemradio")[2]).toHaveFocus();
    press({ key: "ArrowDown" });
    expect(screen.getAllByRole("menuitemradio")[0]).toHaveFocus();
    press({ key: "Enter" });

    expect(onChange).toHaveBeenCalledWith("apple");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("button", { name: "Fruit: Apple" })).toHaveFocus();
  });

  it("jumps by first letter, and Escape closes without choosing", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "Fruit: Banana" }));

    press({ key: "c" });
    expect(screen.getAllByRole("menuitemradio")[2]).toHaveFocus();
    press({ key: "End" });
    press({ key: "Home" });
    expect(screen.getAllByRole("menuitemradio")[0]).toHaveFocus();
    press({ key: "Escape" });

    expect(onChange).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("button", { name: "Fruit: Banana" })).toHaveFocus();
  });

  it("picks with a click and closes on a click elsewhere", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "Fruit: Banana" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Cherry/ }));
    expect(onChange).toHaveBeenCalledWith("cherry");

    fireEvent.click(screen.getByRole("button", { name: "Fruit: Cherry" }));
    // It listens from the next moment on, so that the click that opened it does not close it.
    await act(async () => void (await new Promise((next) => setTimeout(next, 0))));
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("MenuButton that cannot be changed now", () => {
  const show = (disabled: boolean) => (
    <MenuButton
      label="Fruit"
      value="apple"
      choices={CHOICES}
      onChange={vi.fn()}
      disabled={disabled}
      title={disabled ? "Change it later." : undefined}
    />
  );

  it("closes an open list as it is taken away, and leaves it closed after", () => {
    const { rerender } = render(show(false));
    fireEvent.click(screen.getByRole("button", { name: "Fruit: Apple" }));
    expect(screen.getByRole("menu")).toBeInTheDocument();

    rerender(show(true));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("button", { name: "Fruit: Apple" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Fruit: Apple" })).toHaveAttribute(
      "title",
      "Change it later.",
    );

    rerender(show(false));
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("closes from its own button, rather than closing and opening again", async () => {
    render(show(false));
    const button = screen.getByRole("button", { name: "Fruit: Apple" });
    fireEvent.click(button);
    await act(async () => void (await new Promise((next) => setTimeout(next, 0))));
    fireEvent.pointerDown(button);
    fireEvent.click(button);
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

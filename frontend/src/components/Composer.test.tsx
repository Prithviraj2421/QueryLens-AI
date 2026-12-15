import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import Composer from "./Composer";

describe("Composer", () => {
  it("Enter sends and clears; Shift+Enter does not send", () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    const ta = screen.getByLabelText(/Ask a question/) as HTMLTextAreaElement;
    fireEvent.change(ta, { target: { value: "hello" } });
    fireEvent.keyDown(ta, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(ta, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("hello");
    expect(ta.value).toBe("");
  });
  it("shows a 500 char counter and blocks over-length input", () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} />);
    const ta = screen.getByLabelText(/Ask a question/);
    fireEvent.change(ta, { target: { value: "a".repeat(501) } });
    expect(screen.getByText("501/500")).toBeTruthy();
    fireEvent.keyDown(ta, { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
  });
});

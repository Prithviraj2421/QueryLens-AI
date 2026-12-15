import { useState, type KeyboardEvent } from "react";
import { SendHorizontal } from "lucide-react";

export const MAX_QUESTION_CHARS = 500;

export default function Composer({ onSend, disabled, initial = "", hero = false }: { onSend: (q: string) => void; disabled?: boolean; initial?: string; hero?: boolean }) {
  const [text, setText] = useState(initial);
  const over = text.length > MAX_QUESTION_CHARS;
  const canSend = !disabled && !over && text.trim().length > 0;

  const send = () => {
    if (!canSend) return;
    onSend(text.trim());
    setText("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter sends, Shift+Enter inserts a newline. Ignore Enter while an IME composition is active.
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };
  return (
    <form className={`card flex items-end gap-2 p-2 ${hero ? "border-slate-300 shadow-md" : ""}`} onSubmit={(e) => { e.preventDefault(); send(); }}>
      <div className="min-w-0 flex-1">
        <label htmlFor="composer" className="sr-only">Ask a question about the retail data</label>
        <textarea id="composer" rows={hero ? 3 : 2} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey}
          placeholder="Ask a question, e.g. “Which region had the highest net sales in 2025?”"
          className={`w-full resize-none rounded-md border-0 bg-transparent px-2 py-1.5 text-slate-900 placeholder:text-slate-500 focus-visible:ring-0 focus-visible:ring-offset-0 ${hero ? "text-base" : "text-sm"}`} />
        <div className="flex justify-between gap-2 px-2 text-xs text-slate-500">
          <span className="truncate">Enter to send · Shift+Enter for a new line</span>
          <span className={`shrink-0 ${over ? "font-semibold text-red-700" : ""}`} aria-live="polite">{text.length}/{MAX_QUESTION_CHARS}</span>
        </div>
      </div>
      <button type="submit" className="btn btn-primary h-10 px-4" disabled={!canSend} aria-label="Send question">
        <SendHorizontal size={16} aria-hidden="true" /><span className="hidden sm:inline">Ask</span>
      </button>
    </form>
  );
}

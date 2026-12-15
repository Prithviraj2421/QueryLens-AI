import { create } from "zustand";
import type { AskResponse, ContextChip, ConversationContext, Health } from "../types/api";
import { api } from "../services/api";
import { ApiError, toApiError } from "../services/errors";

export interface Turn {
  id: string;
  question: string;
  status: "loading" | "done" | "error";
  response?: AskResponse;
  error?: { kind: ApiError["kind"]; message: string; retryAfterS: number | null };
}

interface AppState {
  health: Health | null;
  healthError: string | null;
  contextError: string | null;
  suggestions: string[];
  turns: Turn[];
  context: ConversationContext | null;
  chips: ContextChip[];
  busy: boolean;
  loadMeta: () => Promise<void>;
  ask: (question: string) => Promise<void>;
  retry: (turnId: string) => Promise<void>;
  newConversation: () => Promise<void>;
  clearContext: () => Promise<void>;
}

let seq = 0;
const nextId = () => `t${Date.now().toString(36)}${++seq}`;

export const useAppStore = create<AppState>((set, get) => ({
  health: null,
  healthError: null,
  contextError: null,
  suggestions: [],
  turns: [],
  context: null,
  chips: [],
  busy: false,

  async loadMeta() {
    // Health, suggestions and context are independent; one failing must not hide the others.
    const [h, s, c] = await Promise.allSettled([api.health(), api.suggestions(), api.context()]);
    set({
      health: h.status === "fulfilled" ? h.value : null,
      healthError: h.status === "rejected" ? toApiError(h.reason).message : null,
      suggestions: s.status === "fulfilled" ? s.value.questions : get().suggestions,
      context: c.status === "fulfilled" ? c.value.context : get().context,
      chips: c.status === "fulfilled" ? c.value.chips : get().chips,
    });
  },

  async ask(question) {
    const q = question.trim();
    if (!q || get().busy) return;
    const id = nextId();
    set((s) => ({ busy: true, turns: [...s.turns, { id, question: q, status: "loading" }] }));
    await runTurn(id, q);
  },

  async retry(turnId) {
    const t = get().turns.find((x) => x.id === turnId);
    if (!t || get().busy) return;
    set((s) => ({ busy: true, turns: s.turns.map((x) => (x.id === turnId ? { id: x.id, question: x.question, status: "loading" } : x)) }));
    await runTurn(turnId, t.question);
  },

  async newConversation() {
    // Local state is cleared first so the UI resets even if the server call fails.
    set({ turns: [], context: null, chips: [], busy: false, contextError: null });
    try {
      const r = await api.resetContext();
      set({ context: r.context, chips: r.chips });
    } catch (e) {
      set({ contextError: toApiError(e).message });
    }
  },

  async clearContext() {
    try {
      const r = await api.resetContext();
      set({ context: r.context, chips: r.chips, contextError: null });
    } catch (e) {
      // Surface the failure; chips stay visible because the server context was NOT cleared.
      set({ contextError: toApiError(e).message });
    }
  },
}));

async function runTurn(id: string, question: string): Promise<void> {
  const patch = (p: Partial<Turn>) =>
    useAppStore.setState((s) => ({ turns: s.turns.map((t) => (t.id === id ? { ...t, ...p } : t)) }));
  try {
    const r = await api.ask(question);
    patch({ status: "done", response: r });
    // Only a successful/analysed answer is allowed to change the context shown to the user.
    useAppStore.setState({ context: r.context, chips: r.context_chips });
  } catch (e) {
    const err = toApiError(e);
    patch({ status: "error", error: { kind: err.kind, message: err.message, retryAfterS: err.retryAfterS } });
  } finally {
    useAppStore.setState({ busy: false });
  }
}

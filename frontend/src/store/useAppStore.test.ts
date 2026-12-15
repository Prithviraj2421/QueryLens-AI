import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "./useAppStore";
import { api } from "../services/api";
import { ApiError } from "../services/errors";
import { mockAsk, EMPTY_CONTEXT } from "../services/mockData";

describe("app store", () => {
  beforeEach(() => useAppStore.setState({ turns: [], chips: [], context: null, busy: false, healthError: null, contextError: null }));
  afterEach(() => vi.restoreAllMocks());

  it("appends a finished turn and adopts the response context/chips", async () => {
    const r = mockAsk("Show net sales by region", "sess-1234", 1);
    vi.spyOn(api, "ask").mockResolvedValue(r);
    await useAppStore.getState().ask("Show net sales by region");
    const s = useAppStore.getState();
    expect(s.turns).toHaveLength(1);
    expect(s.turns[0].status).toBe("done");
    expect(s.chips).toEqual(r.context_chips);
    expect(s.busy).toBe(false);
  });
  it("records transport failures on the turn and allows retry", async () => {
    const spy = vi.spyOn(api, "ask").mockRejectedValueOnce(new ApiError("network", "offline"));
    await useAppStore.getState().ask("q1");
    const t = useAppStore.getState().turns[0];
    expect(t.status).toBe("error");
    expect(t.error?.kind).toBe("network");
    spy.mockResolvedValueOnce(mockAsk("q1", "sess-1234", 2));
    await useAppStore.getState().retry(t.id);
    expect(useAppStore.getState().turns[0].status).toBe("done");
  });
  it("ignores blank questions and concurrent asks", async () => {
    const spy = vi.spyOn(api, "ask").mockResolvedValue(mockAsk("x", "sess-1234", 1));
    await useAppStore.getState().ask("   ");
    expect(spy).not.toHaveBeenCalled();
    useAppStore.setState({ busy: true });
    await useAppStore.getState().ask("real");
    expect(spy).not.toHaveBeenCalled();
  });
  it("newConversation clears turns and chips and calls the reset endpoint", async () => {
    const reset = vi.spyOn(api, "resetContext").mockResolvedValue({ context: EMPTY_CONTEXT, chips: [] });
    useAppStore.setState({ turns: [{ id: "a", question: "q", status: "done" }], chips: [{ kind: "metric", label: "Metric", value: "Net sales" }] });
    await useAppStore.getState().newConversation();
    expect(reset).toHaveBeenCalledTimes(1);
    expect(useAppStore.getState().turns).toEqual([]);
    expect(useAppStore.getState().chips).toEqual([]);
  });
  it("clearContext keeps chips when the server call fails and reports the error", async () => {
    vi.spyOn(api, "resetContext").mockRejectedValue(new ApiError("network", "offline"));
    useAppStore.setState({ chips: [{ kind: "period", label: "Period", value: "2025" }] });
    await useAppStore.getState().clearContext();
    expect(useAppStore.getState().chips).toHaveLength(1);
    expect(useAppStore.getState().contextError).toBe("offline");
  });
});

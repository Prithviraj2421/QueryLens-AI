// jsdom lacks ResizeObserver (used by Recharts' ResponsiveContainer) and scrollTo helpers.
class RO {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
(globalThis as unknown as { ResizeObserver: typeof RO }).ResizeObserver = RO;
Element.prototype.scrollIntoView = Element.prototype.scrollIntoView || (() => {});

// Give layout-less jsdom a real size so Recharts' ResponsiveContainer actually renders SVG.
Element.prototype.getBoundingClientRect = function getBoundingClientRect() {
  return { width: 600, height: 320, top: 0, left: 0, right: 600, bottom: 320, x: 0, y: 0, toJSON: () => ({}) } as DOMRect;
};
Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 600 });
Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => 320 });

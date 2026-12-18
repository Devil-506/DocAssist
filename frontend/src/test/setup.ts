import "@testing-library/jest-dom/vitest";
import { afterEach, beforeAll } from "vitest";
import { cleanup } from "@testing-library/react";

beforeAll(() => {
  // jsdom doesn't implement scrollIntoView at all — any component that
  // calls it (ChatWindow does, to keep the latest message visible) throws
  // an uncaught error in tests otherwise. This is a test-environment gap,
  // not something to work around in the component itself.
  Element.prototype.scrollIntoView = () => {};
});

afterEach(() => {
  cleanup();
  // Every test starts with a clean slate — otherwise a token or API URL
  // saved by one test (via localStorage, which is how the real app
  // persists both) would leak into the next test's assertions.
  localStorage.clear();
});

import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom has no scrollIntoView; recent browsers implement it and return a Promise.
// Mimic the browser so an effect that leaks that Promise fails here, not in Chrome.
Element.prototype.scrollIntoView = function () {
  return Promise.resolve() as unknown as void;
};

afterEach(() => cleanup());

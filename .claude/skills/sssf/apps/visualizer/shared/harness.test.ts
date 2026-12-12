import { expect, test } from "bun:test";
import { harnessName, onSubscription } from "./harness.ts";

test("agy reads as Antigravity; every other harness comes back unchanged", () => {
  expect(harnessName("agy")).toBe("Antigravity");
  expect(harnessName("claude_code")).toBe("claude_code");
  expect(harnessName("pi")).toBe("pi");
});

test("only agy is on a subscription", () => {
  expect(onSubscription("agy")).toBe(true);
  expect(onSubscription("claude_code")).toBe(false);
  expect(onSubscription("pi")).toBe(false);
  expect(onSubscription(null)).toBe(false);
  expect(onSubscription(undefined)).toBe(false);
});

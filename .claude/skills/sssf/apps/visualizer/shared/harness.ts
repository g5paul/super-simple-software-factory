/** Coding agents whose calls a subscription pays for: tokens, no dollar price. */
export const SUBSCRIPTION_AGENTS: readonly string[] = ["agy"];

export function onSubscription(codingAgent: string | null | undefined): boolean {
  return !!codingAgent && SUBSCRIPTION_AGENTS.includes(codingAgent);
}

/** "Antigravity" for agy. Every other value comes back unchanged, so Claude Code and pi read as before. */
export function harnessName(codingAgent: string): string {
  return codingAgent === "agy" ? "Antigravity" : codingAgent;
}

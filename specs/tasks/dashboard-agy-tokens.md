# Show agy calls on the dashboard as subscription use, with their tokens

SSSF can now run a third coding agent, Google's Antigravity CLI, as `coding_agent: agy` (`docs/designs/agy-driver.md`, decision 8). An agy call reports tokens and no dollars, because Google publishes no prices for its models and the engineer's Google plan pays. SSSF writes the call to the trace like any other:
- `agent_start`'s payload has `coding_agent: "agy"` and the model, such as `gemini-4-neon`.
- `agent_end`'s payload has `cost: 0` and `usage` with `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `reasoning_tokens` and `total_tokens`.

The dashboard (`.claude/skills/sssf/apps/visualizer`) doesn't know agy. An agy call shows as $0.00, which reads as free or as a missing price, and anything that sums or compares costs treats it as a cheap call.

## What to change

1. **An agy call shows its tokens, and "subscription" where a price would go.** That covers every place the dashboard shows a call's or an agent's cost.
2. **Run and session totals:**
   - Agy calls stay out of the dollar total.
   - A run that has agy calls says so beside the total, with their token count. For example, "$1.24 + 310k tokens on subscription".
   - A run made only of agy calls shows "subscription", not $0.00.
3. **Every comparison and limit that works from cost leaves agy calls out:**
   - the 24-hour spend against `max_daily_cost`
   - the cost-to-p90 amber flag
   - any per-model price or cost ranking
   
   Their tokens still count wherever the dashboard counts tokens.
4. **The agent's harness shows as "Antigravity"** wherever the dashboard names Claude Code or pi.
5. **Leave the other harnesses alone.** Claude Code and pi calls show exactly as before. That includes a Claude Code subscription call, which still shows its list price.

Use the existing test style for the server (`server/*.test.ts`) and the UI. Build each test's trace rows from the payload shapes above, without running an agent.

## Done when

- A trace with one agy call shows its tokens and "subscription", never $0.00, in the run list, the run view and the agent rows.
- A run with Claude Code and agy calls shows the Claude Code dollars and the agy tokens separately. With agy calls only, it shows "subscription".
- The 24-hour spend and the amber flag give the same answer with or without the agy calls in the trace.
- "Antigravity" appears for an agy agent.
- The existing dashboard tests pass unchanged, and `bun test` passes in the visualizer.

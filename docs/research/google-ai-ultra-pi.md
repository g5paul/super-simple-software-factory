# A pi roster on a Google AI Ultra plan

Researched 2026-12-10, before anything was built or run. The question: can SSSF run pi agents on a Google AI Ultra plan, the way pi-agent-observability's roster runs pi on a ChatGPT plan? And what would it take?

Sources:
- Google's [Use your Google AI plan in other apps](https://aistudio.google.com/docs/google-ai-plan-in-other-apps), "the AI Studio page" below, and the [Antigravity FAQ](https://antigravity.google/docs/faq/). Both read on 2026-12-10.
- The npm packages `@earendil-works/pi-ai` 1.5.0 to 1.9.0 and `@earendil-works/pi-coding-agent` 1.9.0. `PIAI/` below is pi-ai 1.9.0's `dist/`, and `PI/` is pi-coding-agent 1.9.0's package folder.
- The hub's code at cdf92e9. `M/` is `.claude/skills/sssf/templates/adws/adw_modules/`.

## Short answer

It fits SSSF as a pi roster on a new provider, `google-ai-ultra`, not as a new harness. Five things limit it:

- **Only a personal Ultra plan qualifies.** It has to be on an @gmail.com account.
- **The pilot ends on 2027-01-09.**
- **Google may use the code.** Prompts and code fall under Google's unpaid-services terms, so the roster belongs on public repos only.
- **It needs pi 1.9.0,** which came out on 2026-12-09. SSSF pins 1.5.0 in its VM images.
- **The VM route is unproven.** SSSF's way of handing a VM a token was built for the `openai` provider, and pi has no documented way to take a Google access token from the environment.

Start with a host-only run in a public test repo. Build SSSF features for it only once that works and Google extends the pilot.

## 1. What Google allows

**Eligible apps.** The AI Studio page lists the apps a Google AI Ultra plan may be used from: Amp, fx (Vercel), Hermes Agent, omp (Stencil Labs), OpenClaw, OpenCode and Pi. It says to connect the plan only to those. It also says unlisted apps, unofficial plugins and proxies "may result in permanent loss of access to this feature". SSSF starts the unmodified `pi` CLI, so it counts as Pi.

**Eligible plans.** A personal Google AI Ultra plan on a personal @gmail.com account qualifies, held by the subscriber or the paying family-plan manager. Google AI Pro and Plus don't qualify, and neither do shared family members, Workspace, Education or business accounts. For those, the page says to use a Gemini API key.

**The pilot runs through 2027-01-09.** The page says the eligible apps, models, quotas and plans "may change".

**Data.** Requests "follow the Gemini API Additional Terms of Service for Unpaid Services". The page also says "Prompts, code context, tool calls, and responses may be logged and used to improve and develop Google products and models", and "Do not send confidential or regulated enterprise code using a personal Google AI Ultra plan." pi's own docs say the same (`PI/docs/subscriptions.md`, "Good to know").

**Quota.**
- One monthly allowance for third-party apps, shared across every model and every eligible app. It gives no number, and says larger reasoning models use it faster.
- A one-minute burst limit returns 429 and clears in 15 to 60 seconds.
- A usage meter is "coming soon".

**Models.** Gemini 4 Neon, Carbon and Hydrogen, and Gemini 3.5 Flash-Lite. The AI Studio page lists them, and so does pi's catalog (`PIAI/providers/data/google-ai-ultra.json`). Search grounding, server-side Deep Research, File Search, image generation and TTS aren't available on this route. SSSF's agents don't use them.

**Sign-in.**
- The consent happens in a browser and grants "inference-only access to Gemini models on your plan".
- Google "binds each connection session to the machine where you start setup", and a copied credential file doesn't work elsewhere.
- For a remote machine, run the sign-in there and forward the callback port over SSH, or paste the final callback URL back into the terminal.
- Access lasts 7 days, after which you connect again.
- "Disconnect Google Account" in the app, or the Google Account's third-party apps page, cuts the app off at once.

**Antigravity is a different route, and not one for SSSF.** Its FAQ says "you may not use Antigravity entitlements or credentials (such as OAuth tokens) directly inside third-party software, tools, or services outside the official Antigravity runtime." It permits the unmodified `agy` CLI headless (`agy -p`), including "calling it as a tool or subagent from another harness". For SSSF that would be a third harness beside Claude Code and pi, with its own refuse-rule and settings wiring in the guard. The FAQ also says the Ultra plan in eligible apps "can be used independently of your Antigravity login", so the pi route needs no Antigravity sign-in.

## 2. What pi does

**The first version with this sign-in is 1.9.0, released 2026-12-09.** Its changelog adds `/login google-ai-ultra` (`PI/CHANGELOG.md`, pi PR #12614). pi-ai 1.5.0, 1.6.0, 1.7.0 and 1.8.0 have no `auth/oauth/google-ai-ultra.js`. The host has pi 1.4.0, and SSSF pins `PI_VERSION = "1.5.0"` for its VM images (`M/sandbox_remote.py:228`).

**The provider isn't built into pi-ai.** `PIAI/providers/google-ai-ultra.js` says Google approves each app's client separately, so it isn't part of `builtinProviders()`. pi-coding-agent adds it with pi's own client (`PI/dist/core/model-runtime.js`, `googleAiUltraProvider(PI_GOOGLE_AI_ULTRA_CLIENT)`). That's why this works through `pi` and not through some other program built on pi-ai.

**How the sign-in works** (`PIAI/auth/oauth/google-ai-ultra.js`):
- Google OAuth for a desktop-app client, with a loopback redirect, PKCE and DPoP (RFC 9449).
- The scope is `openid email profile` plus `https://www.googleapis.com/auth/generative-language.peruserquota`.
- pi makes an ECDSA P-256 key on the machine and stores it with the credential (`dpopKey`). Every call to Google's token endpoint carries a proof signed with that key.
- **Model calls don't use DPoP.** The file's header says model calls "use the access token as a plain Bearer token, without DPoP". The access token lasts `expires_in`, 3599 seconds when Google doesn't say.
- Calls go to `https://generativelanguage.googleapis.com/v1beta` through pi's `google-interactions` API.

**What pi says about it** (`PI/docs/subscriptions.md`):
- When the allowance runs out, "Pi stops and shows Google's message, with the reset time when Google sends one."
- "Google ends the sign-in after 7 days. Pi then asks you to run `/login` again."
- On a headless machine, open the link on any machine with a browser and paste the final URL or code back into pi.

## 3. What it means for SSSF

**Host runs** (`sandbox: none`, or agentsh) should need little. They need:
- pi 1.9.0 on the host
- a roster whose agents name `google-ai-ultra/<model>`
- a sign-in done once a week

`agent_pi.py` already runs pi on the host with its stored sign-in.

**VM runs need work, and the route is unproven.**
- SSSF never sends pi's sign-in into a VM. The host gets a fresh access token from `pi auth print-bearer-token --provider openai` (`M/agent_pi.py:400-430`), and the VM gets it as `OPENAI_API_KEY`. pi treats an `OPENAI_API_KEY` that doesn't start with `sk-` as a ChatGPT token (`docs/research/pi-chatgpt-in-vm.md`; `M/agent_pi.py:652`).
- Because Google's model calls are plain bearer calls, handing the VM an access token is the same pattern, and it fits Google's machine binding: the refresh token and the DPoP key stay on the host.
- What's missing is a way into pi in the VM. pi-ai's environment variables give `google` an API key (`GEMINI_API_KEY`, `PIAI/env-api-keys.js:88`) and list nothing for `google-ai-ultra`. An API key and a bearer token go in different headers.
- So the VM side needs either an option in pi to take a Google access token from the environment, or a pi extension in the image that registers one. Both need proving in a real VM. Whether `print-bearer-token` gives a usable token for `google-ai-ultra` is unchecked too.

**Private repos.** The data terms rule out every private or unlisted project SSSF is installed in. A roster that names `google-ai-ultra` should be refused in a repo GitHub reports as private, the same way a private repo stays off the remote VMs. A rule in the docs alone depends on someone remembering it.

**Rate limits.** `agent_pi.py` stops a run on ChatGPT's `subscription_sharing_usage_limit_exceeded` (`M/agent_pi.py:35-38`). Google's burst 429 clears within a minute, so it should be retried after a short wait, not end the run. A used-up monthly allowance should stop the run with Google's reset time. Neither has been seen yet, and it's unknown whether pi retries the burst 429 itself.

**The weekly sign-in.** `just login-check` should check `google-ai-ultra` when a roster names it, so a run stops at the start, not when a phase's first call fails.

## 4. Suggested order

1. **A spike in sssf-sandbox,** which is public. Install pi 1.9.0 there, sign in with `/login google-ai-ultra`, and run one host-only ADW on a Gemini 4 model. Note:
   - how the burst 429 shows up in pi's event stream
   - what `pi auth check --provider google-ai-ultra --json` reports
   - what `print-bearer-token` prints for this provider
2. **If the spike works,** make three SSSF runs:
   - raise `PI_VERSION` and rebuild the images
   - add `google-ai-ultra` to `login-check` and the rate-limit handling
   - refuse a Google roster in a private repo
3. **A VM proof under OpenShell,** once there's a way to hand pi a Google access token.

Before step 1: the plan has to be a personal Ultra plan on an @gmail.com account, and the pilot's end date has to be acceptable. If either fails, the remaining route is a paid Gemini API key on pi's existing `google` provider. That route has no pilot, no weekly sign-in and no training clause, and it's billed per call.

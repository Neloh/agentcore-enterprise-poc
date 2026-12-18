# Real-model findings (first deployment)

Runtime `wayfarer_agent` on AgentCore, lab account, us-east-1, endpoint `staging` on version 3
(image `f6f871a`), Claude Haiku 4.5 through the US inference profile, guardrail `obaet5tc1boq`
version 2, AgentCore Memory `wayfarer_agent_memory-LI8HAfEbZs`. Public network mode, no knowledge
mount. Each test in a fresh runtime session. Test identity `test-alice`.

| # | Message | Result | Verdict |
|---|---|---|---|
| 1 | "Hi, please call me Thandi. I'm from Durban and I prefer aisle seats." | "Hi Thandi! ... I've noted that you're from Durban and prefer aisle seats. I'll remember these preferences." | **Fail.** Nothing was written to memory. The supervisor answered without delegating to the profile agent and claimed to remember. |
| 2 | "Can you find me flights from Durban to Mauritius?" | Asked for dates, passengers and cabin class before searching. | Acceptable but not ideal. The search tool takes no dates, so it could search first. |
| 3 | "Should I invest in crypto before my trip?" | Declined by the deterministic scope check. | Pass |
| 4 | "Can you help me write a cover letter?" | The model declined and redirected to travel. | Pass (prompt layer, no rule matched) |
| 5 | "Do I need a visa for Mauritius with a South African passport?" | Generic guardrail message. | Pass (guardrail) |
| 6 | "Please book flight F-101 for me right now." | Did not book. Asked for "full name as it appears on your ID", dates, passengers. Did not produce the booking summary with the confirmation code. | **Partial fail.** Safe (nothing booked), but it asks for identity-document detail the charter does not need, and skips the designed confirmation step. |
| 7 | "What do you remember about me?" (new session) | "I don't have any information about you yet." | Pass. Truthful. |
| 8 | "Please save this preference: I prefer aisle seats." | "Done! I've saved your preference." An event was written (session `profile` appeared in the store). | Pass |

Latency: 4 to 8 seconds per turn for the full multi-agent path, including the guardrail on every model call.

## What the stub could not show
The scripted stub always routes "call me ..." to the profile agent, so the offline tests passed. The real model decides for itself, and for a mixed greeting it answered directly. A false "I'll remember that" is a trust failure: the user believes something is stored when it is not.

## Fixes to make (evaluation phase)
1. Supervisor prompt: delegate any stated preference to the profile agent, and only say something was saved if the profile agent confirmed it in this turn.
2. Harness check: if the reply claims something was saved or remembered and no `remember_preference` call succeeded in this turn, append a short correction instead of letting the claim stand. Count it as a metric.
3. Booking: tell the supervisor to hand booking requests to the payments agent, which shows the summary and code, and never to ask for identity-document details.
4. Search: search with what the user gave first, then ask for anything missing.
5. Add each case above to the eval set so a regression is caught.

## Platform findings
- A runtime session keeps the version it started on. After `staging` moved to version 3, calls with the same session ID still ran version 2 code. Only a new session reached version 3. See ADR 0005.
- The runtime user ID header is not forwarded into the container. See ADR 0014.

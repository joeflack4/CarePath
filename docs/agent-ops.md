# Agent operations: what we decided

How CarePath's AI agents are run: what they may do, how their work is checked, and how a new version goes live. This page
lists the decisions and the open issues. The full design, with its measurements, is in [design-agents.md](design-agents.md).

**Related:** [Mission Control](https://github.com/joeflack4/mission-control/blob/main/docs/agent-ops.md) applies the same ideas to coding agents
([compared below](#shared-with-mission-control)). The [background notes](https://github.com/joeflack4/productivity/blob/main/agent-ops/README.md) are private.

## Decided

| # | Decision | Why | Status |
|---|---|---|---|
| 1 | **The patient's record decides whether work is done.** The agent's own claim is shown beside it | Agents often say "fixed" when nothing changed, and another model is a poor judge of that ([study](https://arxiv.org/abs/2606.09863)) | [Built](design-agents.md#checking-the-result) |
| 2 | **Rules run on the server, outside the model** | A prompt is only a request, and hidden instructions in a message can sway a model | [Built](design-agents.md#tools) |
| 3 | **Each tool is on, ask or off.** Cases can be paused | Someone has to be able to stop one tool quickly | [Built](design-agents.md#tools) |
| 4 | **A person approves only risky steps,** and approves one exact change | People stop reading when they're asked too often | [Built](design-agents.md#tools); showing how approvals are used: [#91](https://github.com/joeflack4/CarePath/issues/91) |
| 5 | **No action happens twice** | A step can work and still time out, and then a retry would repeat it | [Built](design-agents.md#not-twice) |
| 6 | **The agent works for a clinic,** on lost lab results | The work is useful, can be checked, and needs no medical advice | [Built](design-agents.md#the-clinic-service-agent) |
| 7 | **A version covers the prompt, model, rules and help pages together** | Changing any one can break the others | Built. Releasing in steps: [#95](https://github.com/joeflack4/CarePath/issues/95) |
| 8 | **One pinned, low-cost model for each agent,** changed only after a test | Automatic model choice [did no better than chance](https://arxiv.org/abs/2610.02762) in one comparison | [DeepSeek V4.1 Flash](design-agents.md#which-model) |
| 9 | **Cost is counted for each confirmed result,** with failed runs included | A cheap run that fixes nothing isn't cheap | [Built](design-agents.md#evaluation) |
| 10 | **Jev, a decision model, will help with routing and with spotting cases that need a person.** It can only make things stricter | It's fast and cheap, but hostile text can sway it | [Tested for routing](design-agents.md#decisions-and-routing): it got every request right. Not switched on: [to decide](https://github.com/joeflack4/CarePath/issues/101). [On trial for spotting cases](design-agents.md#a-second-opinion-on-trial), without effect |
| 11 | **Agents don't talk to each other.** One leaves a case for another | Each handover can be seen and checked | [Built](design-agents.md#decisions-and-routing) |
| 12 | **Synthetic data only** | It's a public demo | In place |
| 13 | **Search by meaning runs in Postgres,** with pgvector | No second service, and a search can be limited to one patient | Next: [#9](https://github.com/joeflack4/CarePath/issues/9), [#10](https://github.com/joeflack4/CarePath/issues/10). Pinecone if it falls short: [#102](https://github.com/joeflack4/CarePath/issues/102) |

## What is needed next

| Area | Issues |
|---|---|
| **Evaluation** | Harder cases [#85](https://github.com/joeflack4/CarePath/issues/85), failures into test cases [#82](https://github.com/joeflack4/CarePath/issues/82), a check that blocks worse versions [#94](https://github.com/joeflack4/CarePath/issues/94) |
| **Release** | New versions in steps [#95](https://github.com/joeflack4/CarePath/issues/95), a model or provider going away [#96](https://github.com/joeflack4/CarePath/issues/96) |
| **Control** | Undo a code match [#97](https://github.com/joeflack4/CarePath/issues/97) |
| **Access and privacy** | Keep clinics apart [#89](https://github.com/joeflack4/CarePath/issues/89), remove patient details from logs [#15](https://github.com/joeflack4/CarePath/issues/15) |
| **Audit** | Audit trail in FHIR [#98](https://github.com/joeflack4/CarePath/issues/98), OpenTelemetry [#6](https://github.com/joeflack4/CarePath/issues/6) |
| **Tools and search** | MCP [#7](https://github.com/joeflack4/CarePath/issues/7), search by meaning [#9](https://github.com/joeflack4/CarePath/issues/9) and [#10](https://github.com/joeflack4/CarePath/issues/10) |

## Still to decide

- Jev for routing. It would send what a patient typed to one more company: [#101](https://github.com/joeflack4/CarePath/issues/101)
- Whether Jev's second opinion may ask for a person: [#77](https://github.com/joeflack4/CarePath/issues/77)
- Keep or remove the self-hosted models: [#30](https://github.com/joeflack4/CarePath/issues/30)

## Paused

- Running the agent on AWS, with Bedrock and Temporal: [#80](https://github.com/joeflack4/CarePath/issues/80)

## Left out on purpose

- **Our own trace charts.** Other tools do this well. We'll send them standard traces instead.
- **Automatic choice between language models.** See decision 8.
- **Medical advice, and claims of HIPAA compliance.**

## Shared with Mission Control

CarePath's agent works for a clinic. Mission Control watches the coding agents that build software like this.

| Idea | Here | In Mission Control |
|---|---|---|
| Proof of work | The patient's record | [GitHub, git, the web page or the disk](https://github.com/joeflack4/mission-control/blob/main/docs/agent-ops.md#decided) |
| Stopping an agent | Tool switches and pause | Off switch and limits, [#18](https://github.com/joeflack4/mission-control/issues/18) |
| Approvals | One exact change | By risk, [#19](https://github.com/joeflack4/mission-control/issues/19) |
| Jev | Tested for routing, [#101](https://github.com/joeflack4/CarePath/issues/101) | Risky tool calls, [#40](https://github.com/joeflack4/mission-control/issues/40) |
| Failures into tests | [#82](https://github.com/joeflack4/CarePath/issues/82) | [#20](https://github.com/joeflack4/mission-control/issues/20) |
| Cost of a confirmed result | Built | [#39](https://github.com/joeflack4/mission-control/issues/39) |

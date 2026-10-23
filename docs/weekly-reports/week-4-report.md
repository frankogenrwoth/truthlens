# BSE4104 WEEK 4 PROGRESS REPORT

**TRUTHLENS — AI-NATIVE & AGENTIC ENGINEERING CAPSTONE PROJECT**
**WEEK ENDING: 25 SEPTEMBER 2026**
**GROUP NAME: GROUP L EVENING**
**WEEK FOCUS: Tools and Function Calling**

> **Historical report:** This records functionality, names, and test results as
> reported for Week 4 (25 September 2026); it is not a description of the
> current implementation. See the [current technical tool catalogue](../tool-catalogue.md)
> for today's registry and behavior. The original plain-language Week 4
> overview is preserved in the [historical catalogue](../tools/archive/tool-catalogue-week4.md).

| NAME | REGISTRATION NUMBER |
|---|---|
| OGENRWOTH JIM FRANK | 23/U/16562/PS |
| SABUNYO SAUL | 23/U/17172/PS |
| MUKYALA DORCUS NANDY | 23/U/11911/EVE |

---

## 1. Work Completed Against Week 4 Objectives

Week 4 focused on moving TruthLens beyond answer generation by giving the system explicit, safe,
permission-controlled capabilities. The team defined a tool layer, implemented it through the
orchestration layer, added the system's first side-effecting action behind a human approval gate,
and tested the whole tool surface against failure and authorization conditions.

**Tool catalogue and schemas.** Three tools are now defined, documented and implemented, each with
a written contract covering purpose, input schema, output schema, authorization and failure
behaviour. The Week 4 overview is preserved at
[`docs/tools/archive/tool-catalogue-week4.md`](../tools/archive/tool-catalogue-week4.md).

| Tool | Category | Side effect | Authorization |
|---|---|---|---|
| `search_web` | Retrieval — open web | None (read-only) | `web_search` permission, denied in corpus-only mode |
| `query_corpus` | Retrieval — controlled corpus | None (read-only) | `corpus_search` permission, denied in ungrounded mode |
| `store_document` | Persistence | **Writes to database** | Retrieval-mode permission **plus** explicit human approval |

This satisfies the brief's requirement for at least two tools, and exceeds it: three are
delivered, and one performs a low-risk side effect, which the brief asked for specifically.

**Tool calling through the orchestration layer.** Tools are dispatched from pipeline nodes inside
the compiled LangGraph workflow, not called ad hoc. Which tools exist is decided by the
investigation's retrieval mode, and a tool that a mode does not permit is never registered in the
graph at all. The tool gateway independently re-checks permission at the moment of every call, so
a wiring mistake still cannot reach a restricted source.

**The first side-effecting action, behind human approval.** `store_document` persists a completed
investigation to durable storage. Because it is the only tool in the system that changes anything,
it is the only one behind an approval gate. A confirmable question framework was built to support
it: the graph suspends at the gate, presents the question, records the answer, and resumes — so
the workflow remains testable and an unanswered prompt is a representable state rather than an
accident of terminal input.

**Failure and authorization test evidence.** A test plan and a results record were produced for
the whole tool surface, written against static fixtures with no network, no live API key and no
real corpus, and all run against one worked claim.

| Category | Cases | Result |
|---|---|---|
| Normal invocation | 8 | 8/8 |
| Missing / invalid parameters | 7 | 7/7 |
| Unauthorized requests | 7 | 7/7 |
| Unavailable service | 6 | 6/6 |
| Unexpected tool response | 11 | 11/11 (3 pin real defects) |
| Human approval flow | 17 | 17/17 |
| Worked-claim cross-checks | 3 | 3/3 |
| **Total tool-related** | **59** | **59 passed, 0 failed** |

The full project unit suite stands at **120 tests, all passing**. Three cases pass *because* they
pin a confirmed defect and are expected to turn red once the mapper is hardened.

**Delivery timing — recorded openly.** As with Week 3, the body of this work was executed later
than the 14-day window it was planned into. ClickUp tasks were tracked against Week 4, but the
commits for the approval framework, the approval gate, the CLI wiring and the failure-mode tests
land on 29–30 September. The deliverables are complete; the schedule has slipped. The group is
recording this rather than restating the dates, because the commit history is submitted evidence
and the discrepancy is discoverable from it.

**Updated architecture diagram — not complete.** The system context diagram and the initial
architecture document both predate the tool layer and the approval gate, and neither has been
revised to show the three tools, the permission gate, the approval gate or the suspend/resume
path. The updated architecture diagram is **outstanding** and is the first item of the Week 5
plan. Where possible it will be produced as the agent architecture diagram, so that one artefact
discharges both obligations rather than being drawn twice.

| Brief deliverable | Status |
|---|---|
| Tool catalogue and tool/API schemas | Complete |
| Working demonstration of at least two tools | Complete (three tools) |
| Failure / authorization test evidence | Complete (59 tool-related cases) |
| Updated architecture diagram | **Outstanding** |
| Week 4 progress report | Complete (this document) |

## 2. Key Engineering Decisions and Rationale

**Authorization and consent are separate axes, and the design keeps them separate.** Retrieval
mode decides what the agent is *allowed* to do; the approval gate decides whether a human
*agrees* to a particular action. Neither can substitute for the other. The store-and-document
tool is not a retrieval permission, and a test asserts that it is absent from the retrieval
permission structure entirely. Conflating the two is the most common way tool systems leak, so
the group separated them explicitly rather than adding a second boolean to one struct.

**Two independent controls, not one.** Unauthorized tools are excluded when the graph is built
*and* refused at call time by the gateway. Either alone would be sufficient; together they mean a
mistake in wiring fails safe. This is why the authorization tests assert on the provider's call
count rather than only on the raised error — they prove the request was blocked *before* it left
the system, not caught afterwards.

**Authority fails closed; availability fails open.** A permission denial is always respected and
never swallowed. A provider outage is absorbed, and the run degrades to the evidence it can still
gather rather than collapsing. Trading authority for availability would be the wrong trade; losing
the whole investigation to a slow search service would be an equally wrong one.

**The approval gate defaults to refusing when nobody answered.** Question defaults are permissive
so that an unattended run is never blocked by a permission gate — but that permissive default is
applied *only* when there was no human available to ask. A prompt that was asked and never
answered resolves to a refusal. A team member found and fixed this during the week: the original
implementation would treat an unanswered prompt as consent, so a typo or a closed terminal could
approve a database write. The gate now distinguishes *nobody was there* from *somebody did not
answer*, and the fix is covered by tests that invert the default to prove the behaviour actually
flips.

**Refusal and failure are outcomes, not exceptions.** A declined write returns the verdict with a
recorded status of declined. A storage failure records a status of failed and still returns the
verdict. Neither discards completed analysis, because throwing away a finished investigation
because a side effect did not land would punish the user for a system problem.

**The worked claim was chosen to be unanswerable from our own corpus.** The evaluation runs
against a claim about a living person's age, which Ugandan legislation cannot settle. An empty
corpus result is therefore the *correct* answer, and a run in corpus-only mode should refuse to
search rather than guess. This makes the permission matrix decide whether the claim is answerable
at all, which is a sharper demonstration of authorization than asserting that a tool is
unavailable.

**Tests are hermetic by construction.** Every fixture is a stub standing in for one port, so the
suite needs no network, no credentials and no live corpus, and returns identical results on any
machine. That determinism is what makes the three defect-pinning tests trustworthy.

## 3. Failures / Challenges and Current Response

**Failure 1 — An unanswered approval prompt was treated as consent (found and fixed this week).**
The approval gate applied its permissive default to any prompt that did not return a clear
answer. In practice this meant a mistyped response or a closed terminal could approve a database
write. *Root cause:* the gate could not distinguish an absent human from an uncooperative one.
*Response:* implemented the distinction — a prompt that was issued and not answered now refuses,
while a genuinely unattended non-interactive run still proceeds and is flagged as
auto-approved. Seventeen approval tests now cover approval, refusal, retry exhaustion, end of
input, questioner failure and the disabled-gate path, including an approved write verified through
to a real database file.

**Failure 2 — Three real defects in the web-search response mapper (found, pinned, not yet fixed).**
Testing surfaced three unguarded type assumptions when a provider returns an unexpected shape: a
non-numeric relevance score raises, a non-dictionary entry in the results list raises, and a
non-numeric response time raises. All three are pinned by tests that currently pass because they
assert the failure. *Root cause:* the mapper trusts the provider's field types at the boundary
rather than validating them.

**Failure 3 — The consequential one: silent evidence loss.** The web-search node catches all
errors and substitutes an empty result, which protects the run from a provider outage. The side
effect is that the mapper defects above are also absorbed. An end-to-end run therefore *succeeds*
while silently losing every piece of web evidence. A grounded verdict could rest on corpus
evidence alone with nothing in the output indicating the web half had vanished. This was found by
a test, not by inspection. *Response:* the three defects are recorded as the highest-priority open
items with fix locations identified. The fix belongs in the response mapper, not the node — a
guarded numeric parse and a type check that skips malformed entries — so that the node's
catch-all remains an outer backstop rather than the primary defence. Once fixed, the three pinning
tests are to be rewritten to assert clean degradation.

**Failure 4 — An unreadable storage outcome for API callers (contract gap).** The workflow returns
only the completed investigation, so a declined or failed save is visible in graph state but not to
an HTTP client. *Response:* recorded as an open item. The correct fix is to widen the workflow
return contract, which is a deliberate change rather than a quick patch.

**Challenge — Test infrastructure did not match its documentation.** The test suite is not an
importable package, so the documented discovery command fails, and the test README advertises
directories and commands that do not exist. *Response:* the working invocation is recorded in the
results document. The package and README corrections are open.

**Challenge — Tool selection is fixed per mode, not chosen by the model.** The model currently
decides what to say, not which tool to invoke. This was a conscious decision for Week 4: it keeps
every invocation auditable and every authorization check trivially provable. *Response:* deferred
by design to Week 5, where bounded tool selection becomes part of the agent's task contract
rather than an unexamined capability.

## 4. Individual Contribution Summary

| Team Member | Week 4 Task Owned | Output / Contribution | Evidence |
|---|---|---|---|
| **Ogenrwoth Jim Frank** | Tool gateway and permission enforcement; approval gate and suspend/resume question framework; CLI, config and dependency-injection wiring; `store_document` tool; tool catalogue; failure-mode test plan and 59-case results | `ToolGateway`, `ToolPermissions`, interruptible question framework, approval-gated persistence node, tool catalogue, test plan and results | `0cfe353`, `349cbe6`, `122ea32`, `2b94546`, `ae4226b`, `befdf06`, `cd4dd59`, `8a9b666` |
| **Sabunyo Saul** | *To be completed by member* | *To be completed by member* | *To be completed by member* |
| **Mukyala Dorcus Nandy** | *To be completed by member* | *To be completed by member* | *To be completed by member* |

> **Note on individual accountability.** Every Week 4 commit in the repository is currently
> attributed to one member. The brief requires that every member own identifiable tasks each week
> and be able to explain the work they submit, so the two rows above must be completed with each
> member's actual contribution before submission. The entries should reflect real work — including
> review, testing, documentation, evidence and ClickUp maintenance that may not generate commits —
> and must not be filled in to satisfy the form.

## 5. Repository and ClickUp Evidence

| Evidence Item | Link / Reference |
|---|---|
| GitHub repository | https://github.com/frankogenrwoth/truthlens |
| ClickUp project board | https://sharing.clickup.com/1200440000000617/t/h/123tcvwd54x/KSAFYP6K05ZVD5U |
| Tool catalogue and schemas | [`docs/tools/archive/tool-catalogue-week4.md`](../tools/archive/tool-catalogue-week4.md) |
| `store_document` tool and approval gate | documented in commit `ae4226b`; `src/infrastructure/pipeline/nodes.py`, `src/infrastructure/tool_gateway.py`, `src/domain/permissions.py` |
| Test plan | `docs/testing/tool-test-plan.md` |
| Test results | `docs/testing/tool-test-results.md` |
| Tests | `tests/unit/test_tool_invocation.py` (42), `tests/unit/test_store_document_approval.py` (17), `tests/unit/test_user_interaction.py` (31), `tests/unit/test_investigation_store.py` (11) |
| Full unit suite | 120 tests, all passing, hermetic (no network, no live key) |
| Key commits (29–30 Sep) | `0cfe353` retrieval modes and tool access · `349cbe6` interruptible question framework · `122ea32` approval-gated persistence · `2b94546` config, DI and CLI wiring · `ae4226b` tool and gate documentation · `befdf06` unanswered-prompt refusal fix · `cd4dd59` tool failure-mode tests · `8a9b666` test plan and results |

## 6. Plan for Week 5

The Week 5 plan follows the project brief's progression from tools to a bounded agent.

- **All:** produce the outstanding architecture diagram as the **agent architecture diagram**,
  showing the three tools, the permission gate, the approval gate, the suspend/resume path and
  the planned sense/plan/act/observe/stop loop — closing the Week 4 deliverable and the Week 5
  deliverable together.
- **Frank:** implement one goal-directed multi-step workflow that chooses among the approved
  tools, with maximum iterations, stop conditions and human hand-off defined in a written **agent
  task contract**; wire the existing iteration-limit and step-trace scaffolding into enforced
  behaviour rather than configuration that is declared but unread.
- **All:** capture at least three execution traces, including one genuine failure or recovery
  case, and persist traces to the evidence directory so they are reviewable artefacts.
- **All:** fix the three pinned response-mapper defects and re-run the 59-case tool suite, so the
  defect-pinning tests can be rewritten to assert clean degradation.
- **All:** correct the test package structure and README so the documented test command runs.
- **All:** close the two remaining test-infrastructure items and the storage-contract gap if
  capacity allows, since both were identified this week and would otherwise carry forward.

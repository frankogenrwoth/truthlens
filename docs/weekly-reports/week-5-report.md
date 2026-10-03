# BSE4104 CAPSTONE PROJECT
## TRUTHLENS WEEK 5 PROGRESS REPORT

Week Ending: Friday, 2 October 2026
Group: Group L Evening
Submitted by: Ogenrwoth Jim Frank

| NAME | REGISTRATION NUMBER |
|---|---|
| OGENRWOTH JIM FRANK | 23/U/16562/PS |
| SABUNYO SAUL | 23/U/17172/PS |
| MUKYALA DORCUS NANDY | 23/U/11911/EVE |

## Work Completed Against Weekly Objectives

**Tool development:** The claim analysis workflow was updated to use tool calls governed by explicit stop conditions and call limits.

**Controlled tool access:** Corpus search and web search are now implemented as tools, and both are gated by the permission module.

**Human approval:** A human requirement remains a gate for tool actions such as saving a document when the system is run in interactive mode.

**Failure handling:** Execution trace analysis was carried out across different claims to determine which tools are called, how they are called, and at which points in the workflow.

## Key Engineering Decisions and Why They Were Made

**Permission before action:** Web search and corpus search are called through the permission model, and saving a document in interactive mode additionally requires human approval. This keeps tool access under explicit control before any action is taken.

**Human approval for important actions:** Approval is required before any save operation, so higher-impact actions that change information in the system remain under human control.

**Reliable testing:** Each proposition within a claim is now handled independently, and the evidence for each proposition is treated on its own. A combine-verdict step was added afterwards to merge the individual proposition results into a single claim verdict. This isolates failures to the proposition that caused them and makes the test results more dependable.

## Challenges and Current Response

**Unexpected web-search responses:** Three issues were found when the web-search service returned information in an unexpected format. The issues have been recorded with tests and will be fixed in Week 6.

**Approval behaviour:** Running the tool through the API bypasses the write tool permission, so a persistence key will be added as a true or false value in the JSON body of requests to close this gap.

## Links to Relevant GitHub / ClickUp Evidence

GitHub: repository
ClickUp board: clickup board

## Individual Contribution Summary

| Member | Task Owned |
|---|---|
| Ogenrwoth Jim Frank | New agent design implementation and summarising the report for Week 5 |
| Sabunyo Saul | New agent planning and documentation update on workflow diagrams |
| Mukyala Dorcus | Execution trace analysis for workflow analysis and planning |

## Plan for Week 6

Model the workflow and session state explicitly, covering what state is tracked, when it updates, and when it is cleaned up, and produce a state model diagram showing states, transitions and triggers.

Implement one justified persistent-memory use case, such as an approved preference, case history or prior task result, including the memory schema and the read and write operations.

Document what is stored in memory and why, who can read and write it, and the retention and deletion policy.

Demonstrate that memory improves a legitimate task, showing a before-and-after comparison without memory silently controlling critical decisions.

Implement one external integration, or document one project capability as an MCP-style interface, covering the capability, its inputs and outputs, its permissions and its security boundary.

Write the Week 6 progress report and continue improving TruthLens toward a reliable, controlled and increasingly agentic fact-checking system.
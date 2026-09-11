# BSE4104 Capstone Project — Full Task Breakdown

## Project: TruthLens

---

## WEEK 1 (Aug 31 – Sept 4): Problem Framing and AI-Native Requirements

### Task 1: Project Charter
**Primary Owner:** Project/Requirements Lead
**Due:** Sept 4

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 1.1 | Select use case | Project Lead | Pick one approved use case from the brief or propose an alternative of similar complexity | |
| 1.2 | Define target user | Project Lead | Specific user role, context, and needs | |
| 1.3 | Describe current pain point | Project Lead | What problem exists today without the system | |
| 1.4 | Write AI value justification | AI Lead | Why AI is needed vs deterministic approach | |
| 1.5 | Define scope boundaries | Project Lead | What's in scope, what's out, assumptions | |
| 1.6 | Write minimum proposal statement | Project Lead | Fill in: "Our system helps [user] complete [task]. AI is used for [reason]. Deterministic software remains responsible for [rules]. The agent may use [tools] but may not [prohibited]. We will build and evaluate using [data]." | |
| 1.7 | Document constraints | Project Lead | Data availability, tools, time, technical limitations | |
| 1.8 | Team review & sign-off | Everyone | All members read, discuss, and approve the charter | |

---

### Task 2: User Stories & Acceptance Criteria
**Primary Owner:** Project/Requirements Lead
**Due:** Sept 4

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 2.1 | Draft 8-12 user stories | Project Lead | Format: "As a [user], I want [goal], so that [benefit]" | |
| 2.2 | Write acceptance criteria | Project Lead | 2-4 testable conditions per story | |
| 2.3 | Classify by priority | QA Lead | Must-have (Week 1-4) vs nice-to-have (Week 5-8) | |
| 2.4 | Map stories to AI Boundary Matrix | AI Lead | Ensure each story aligns with the boundary decisions | |
| 2.5 | Team validation | Everyone | Confirm stories match charter and are realistic for 8 weeks | |

---

### Task 3: AI Boundary Matrix
**Primary Owner:** AI Engineering Lead
**Due:** Sept 4

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 3.1 | List all system actions | AI Lead | Every action the system will perform | |
| 3.2 | Classify each action | AI Lead | Column 1: AI handles (reasoning, generation, retrieval, planning) | |
| 3.3 | Classify each action | AI Lead | Column 2: Deterministic software handles (validation, rules, authorization) | |
| 3.4 | Classify each action | AI Lead | Column 3: Requires human approval (high-impact decisions) | |
| 3.5 | Define prohibited actions | QA Lead | What the system must never do autonomously | |
| 3.6 | Define safety boundaries | QA Lead | Reference the brief's use case safety guidelines | |
| 3.7 | Document approval triggers | AI Lead | When the system must pause and ask for human confirmation | |
| 3.8 | Team review | Everyone | Validate all boundaries are correct and complete | |

---

### Task 4: Initial Architecture/Context Diagram
**Primary Owner:** Application/Integration Lead
**Due:** Sept 4

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 4.1 | Draw system context diagram | App Lead | Show users, system boundary, external services, data sources | |
| 4.2 | Identify major components | App Lead | Frontend, backend/API, model, RAG pipeline, data stores | |
| 4.3 | Map data flow | App Lead | How data moves: user input → model → retrieval → response | |
| 4.4 | Mark AI vs deterministic boundaries | App Lead | Use different colors/shapes for AI and non-AI components | |
| 4.5 | Show human approval points | App Lead | Where the system pauses for human input | |
| 4.6 | Team feedback | Everyone | Validate diagram matches the charter and matrix | |

---

### Task 5: GitHub + ClickUp Setup
**Primary Owner:** DevOps/Documentation Lead
**Due:** Sept 3

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 5.1 | Create GitHub repository | DevOps | Public or private, named appropriately | |
| 5.2 | Set up folder structure | DevOps | docs/, prompts/, knowledge/, src/, tests/, evidence/ | |
| 5.3 | Write initial README.md | DevOps | Project name, team members, description, how to run | |
| 5.4 | Create .env.example | DevOps | Template with placeholder keys (never commit real secrets) | |
| 5.5 | Set up branch protection | DevOps | Require PR reviews before merge to main | |
| 5.6 | Add .gitignore | DevOps | Ignore .env, node_modules, __pycache__, etc. | |
| 5.7 | Create ClickUp workspace | DevOps | Name: BSE4104 Capstone - TruthLens | |
| 5.8 | Create 8 weekly folders | DevOps | Week 1 through Week 8 | |
| 5.9 | Create lists per folder | DevOps | Deliverables, Reading & Research, Meetings & Decisions | |
| 5.10 | Add custom fields | DevOps | Status (To Do/In Progress/Review/Done), Priority (High/Medium/Low), Owner | |
| 5.11 | Add all Week 1 tasks | DevOps | All tasks and subtasks from this document | |
| 5.12 | Assign tasks to team members | DevOps | Each person gets 2-3 tasks minimum | |
| 5.13 | Set due dates | DevOps | All Week 1 deliverables due Sept 4 | |
| 5.14 | Take evidence screenshots | DevOps | Screenshot of repo structure + ClickUp board | |

---

### Task 6: Week 1 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Sept 4

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 6.1 | Summarize work completed | Project Lead | What was done against weekly objectives | |
| 6.2 | List key decisions & rationale | Project Lead | Why this use case, why this architecture approach | |
| 6.3 | Document failures/challenges | Everyone | What went wrong, what's blocked, how you responded | |
| 6.4 | Collect evidence links | DevOps | GitHub commits, PRs, ClickUp board links | |
| 6.5 | Write individual contributions | Project Lead | Member name, task owned, evidence (commit link or screenshot) | |
| 6.6 | Write plan for Week 2 | Project Lead | What's next, who's doing what | |
| 6.7 | Final review | Everyone | Read report, confirm accuracy | |

---

### Week 1 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 1: "The AI Coding Spectrum"; "Programming with Intent"; "Benefits and Limitations" | pp. 4-16, 30-38 |
| Huyen, *AI Engineering* | Ch. 1: "Foundation Model Use Cases"; "Planning AI Applications"; "The AI Engineering Stack" | pp. 16-47 |
| Lanham, *AI Agents in Action* | Ch. 1: "Defining agents"; "Component systems of an agent"; "Why agents?" | pp. 1-11 |

---

## WEEK 2 (Sept 7 – Sept 11): Foundation-Model Engineering and Prompting

### Task 7: Model Selection & Integration
**Primary Owner:** AI Engineering Lead
**Due:** Sept 11

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 7.1 | Research available models | AI Lead | Compare options: capability, cost, latency, privacy, access | |
| 7.2 | Write Model Selection Note | AI Lead | 1 page max: why this model, trade-offs considered | |
| 7.3 | Set up API access / local model | DevOps | Keys, environment, rate limits documented | |
| 7.4 | Integrate model into application | App Lead | Basic call: input → model → output | |
| 7.5 | Document model parameters | AI Lead | Temperature, max tokens, system prompt defaults | |
| 7.6 | Test basic interaction | Everyone | Verify model responds correctly to simple inputs | |

---

### Task 8: Prompt Engineering
**Primary Owner:** AI Engineering Lead
**Due:** Sept 11

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 8.1 | Write Prompt Specification v1.0 | AI Lead | Role, task, context, constraints, output format, failure behavior | |
| 8.2 | Store prompt in prompts/ folder | AI Lead | Version-controlled, named clearly | |
| 8.3 | Create prompt iteration #2 | AI Lead | Improve based on test results | |
| 8.4 | Store prompt iteration #2 | AI Lead | With change notes explaining what changed and why | |
| 8.5 | Document prompt design rationale | AI Lead | Why these choices, what alternatives were considered | |

---

### Task 9: Prompt Evaluation
**Primary Owner:** QA/Security Lead
**Due:** Sept 11

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 9.1 | Design 10 test cases | QA Lead | Cover normal, edge, and failure scenarios | |
| 9.2 | Run tests against Prompt v1 | QA Lead | Record actual output for each case | |
| 9.3 | Run tests against Prompt v2 | QA Lead | Compare results, note improvements | |
| 9.4 | Build evaluation table | QA Lead | Columns: test case, expected, actual v1, actual v2, pass/fail | |
| 9.5 | Document failures | QA Lead | What went wrong, root cause, how prompt was adjusted | |
| 9.6 | Team review | Everyone | Discuss which prompt version to proceed with | |

---

### Task 10: Week 2 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Sept 11

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 10.1 | Summarize work completed | Project Lead | Against weekly objectives | |
| 10.2 | Document model/prompt decisions | AI Lead | What was chosen and why | |
| 10.3 | Document failures/challenges | Everyone | What went wrong | |
| 10.4 | Collect evidence links | DevOps | GitHub commits, prompt versions, ClickUp links | |
| 10.5 | Write individual contributions | Project Lead | Member, task, evidence | |
| 10.6 | Plan for Week 3 | Project Lead | What's next | |

---

### Week 2 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 1: "AI Models: The Landscape for Code Generation"; Ch. 2: prompt engineering | pp. 25-30, 40-63 |
| Huyen, *AI Engineering* | Ch. 2: "The Probabilistic Nature of AI"; Ch. 5: prompting basics and best practices | pp. 105-111, 212-235 |
| Lanham, *AI Agents in Action* | Ch. 2: "Prompting LLMs with prompt engineering"; "Choosing the optimal LLM" | pp. 25-36 |

---

## WEEK 3 (Sept 14 – Sept 18): Context Engineering and RAG

### Task 11: Corpus Assembly
**Primary Owner:** Application/Integration Lead
**Due:** Sept 18

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 11.1 | Identify data sources | App Lead | 10-50 documents or equivalent records | |
| 11.2 | Collect and organize corpus | App Lead | Store in knowledge/ folder | |
| 11.3 | Record provenance | DevOps | Source, date obtained, license/authorization for each document | |
| 11.4 | Create Corpus/Source Register | App Lead | Table: document name, source, type, purpose, provenance | |
| 11.5 | Validate data is public/authorized | QA Lead | Confirm no restricted data is used | |

---

### Task 12: RAG Pipeline Implementation
**Primary Owner:** AI Engineering Lead
**Due:** Sept 18

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 12.1 | Choose embedding model | AI Lead | Documented rationale for choice | |
| 12.2 | Implement text chunking/segmentation | AI Lead | Define chunk size, overlap, strategy | |
| 12.3 | Build indexing pipeline | AI Lead | Chunks → embeddings → vector store | |
| 12.4 | Implement retrieval | AI Lead | Query → top-k results → context construction | |
| 12.5 | Add source grounding to responses | AI Lead | Show which document(s) support the answer | |
| 12.6 | Handle unanswerable questions | AI Lead | When retrieval finds nothing relevant, say so | |
| 12.7 | Draw RAG architecture diagram | App Lead | Corpus → chunking → embedding → retrieval → model | |

---

### Task 13: RAG Evaluation
**Primary Owner:** QA/Security Lead
**Due:** Sept 18

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 13.1 | Design 15 test questions | QA Lead | 5 answerable, 5 partially answerable, 5 unanswerable | |
| 13.2 | Run tests against RAG pipeline | QA Lead | Record answer, source cited, correctness | |
| 13.3 | Build evaluation table | QA Lead | Columns: question, type, expected, actual, source, pass/fail | |
| 13.4 | Document 3+ retrieval failures | QA Lead | What failed, root cause, what retrieval missed | |
| 13.5 | Suggest retrieval improvements | AI Lead | Based on failure analysis | |
| 13.6 | Team review | Everyone | Discuss results and next steps | |

---

### Task 14: Week 3 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Sept 18

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 14.1 | Summarize work completed | Project Lead | Against weekly objectives | |
| 14.2 | Document RAG decisions | AI Lead | Chunking strategy, embedding model, retrieval approach | |
| 14.3 | Document failures/challenges | Everyone | Retrieval failures, data issues | |
| 14.4 | Collect evidence links | DevOps | GitHub commits, RAG evaluation, ClickUp links | |
| 14.5 | Write individual contributions | Project Lead | Member, task, evidence | |
| 14.6 | Plan for Week 4 | Project Lead | What's next | |

---

### Week 3 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 2: "Prompting Techniques" and "Advanced Prompting" (supplementary) | pp. 49-63 |
| Huyen, *AI Engineering* | Ch. 6: "RAG" — architecture, retrieval algorithms, optimization | pp. 253-275 |
| Lanham, *AI Agents in Action* | Ch. 8: "Understanding retrieval in AI applications," RAG construction | pp. 181-196 |

---

## WEEK 4 (Sept 21 – Sept 25): Tools and Function Calling

### Task 15: Tool Design
**Primary Owner:** AI Engineering Lead
**Due:** Sept 25

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 15.1 | Identify required tools (minimum 2) | AI Lead | What tools the system needs | |
| 15.2 | Define Tool #1 contract | AI Lead | Purpose, input schema, output schema, authorization, failure behavior | |
| 15.3 | Define Tool #2 contract | AI Lead | Same fields as above | |
| 15.4 | Decide which tool has side effect | AI Lead | At least one must create a record (e.g., ticket, draft) | |
| 15.5 | Define authorization rules | QA Lead | Who can call each tool, under what conditions | |
| 15.6 | Define tool allow-list | QA Lead | Only approved tools the agent can use | |
| 15.7 | Create Tool Catalogue document | AI Lead | All tools with schemas and permissions in docs/ | |

---

### Task 16: Tool Implementation
**Primary Owner:** Application/Integration Lead
**Due:** Sept 25

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 16.1 | Implement Tool #1 | App Lead | Function with schema validation | |
| 16.2 | Implement Tool #2 | App Lead | Function with schema validation | |
| 16.3 | Wire tools to model/orchestration | App Lead | Model can call tools via function calling | |
| 16.4 | Implement tool allow-list | App Lead | Only approved tools are callable | |
| 15.5 | Add human approval before side-effect tool | App Lead | Pause and confirm before creating records | |

---

### Task 17: Tool Testing
**Primary Owner:** QA/Security Lead
**Due:** Sept 25

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 17.1 | Test normal tool invocation | QA Lead | Happy path: correct input → correct output | |
| 17.2 | Test missing parameters | QA Lead | What happens when required fields are empty | |
| 17.3 | Test unauthorized requests | QA Lead | Tool called without permission | |
| 17.4 | Test unavailable service | QA Lead | Tool's backend is down | |
| 17.5 | Test unexpected tool response | QA Lead | Tool returns malformed data | |
| 17.6 | Test human approval flow | QA Lead | Side-effect tool pauses correctly | |
| 17.7 | Document all test results | QA Lead | Pass/fail table with evidence | |

---

### Task 18: Week 4 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Sept 25

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 18.1 | Summarize work completed | Project Lead | Against weekly objectives | |
| 18.2 | Document tool decisions | AI Lead | Tool contracts, schemas, authorization | |
| 18.3 | Document failures/challenges | Everyone | Tool failures, integration issues | |
| 18.4 | Collect evidence links | DevOps | GitHub commits, tool test results, ClickUp links | |
| 18.5 | Write individual contributions | Project Lead | Member, task, evidence | |
| 18.6 | Plan for Week 5 | Project Lead | What's next | |
| 18.7 | Update architecture diagram | App Lead | Show tools in the system diagram | |

---

### Week 4 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 10: "How Do Autonomous Coding Agents Work?"; "Challenges and Limitations" | pp. 188-204 |
| Huyen, *AI Engineering* | Ch. 6: "Agent Overview" and "Tools" | pp. 275-281 |
| Lanham, *AI Agents in Action* | Ch. 5: "Defining agent actions"; "Executing functions" | pp. 99-107 |

---

## WEEK 5 (Sept 28 – Oct 2): Agent Architecture and Bounded Autonomy

### Task 19: Agent Workflow Design
**Primary Owner:** AI Engineering Lead
**Due:** Oct 2

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 19.1 | Identify one multi-step task | AI Lead | A task that genuinely benefits from multi-step decisions | |
| 19.2 | Design Sense → Plan → Act → Observe → Stop loop | AI Lead | Define each stage | |
| 19.3 | Define maximum iterations | AI Lead | Hard limit on loop cycles | |
| 19.4 | Define approved tools for agent | AI Lead | Subset of tools the agent can use | |
| 19.5 | Define stop conditions | AI Lead | When does the agent stop? Success, failure, timeout | |
| 19.6 | Define human hand-off conditions | QA Lead | When does the agent ask for help | |
| 19.7 | Write Agent Task Contract | AI Lead | Goal, tools, state, limits, stop conditions | |

---

### Task 20: Agent Implementation
**Primary Owner:** Application/Integration Lead
**Due:** Oct 2

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 20.1 | Implement agent loop | App Lead | Sense/Context → Plan/Decide → Act/Tool → Observe → Stop/Re-plan | |
| 20.2 | Wire agent to tools | App Lead | Agent calls approved tools | |
| 20.3 | Implement iteration limits | App Lead | Agent stops after max iterations | |
| 20.4 | Implement stop conditions | App Lead | Agent stops on success, failure, or timeout | |
| 20.5 | Implement human hand-off | App Lead | Agent pauses and requests approval when needed | |

---

### Task 21: Agent Execution Traces
**Primary Owner:** QA/Security Lead
**Due:** Oct 2

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 21.1 | Run successful workflow | QA Lead | Capture full execution trace | |
| 21.2 | Run second successful workflow | QA Lead | Different input, same workflow | |
| 21.3 | Run failure/recovery case | QA Lead | Deliberately trigger failure, capture recovery | |
| 21.4 | Save traces to evidence/traces/ | DevOps | Timestamped, with input/output | |
| 21.5 | Document what each trace shows | QA Lead | Narration of agent decisions at each step | |

---

### Task 22: Week 5 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Oct 2

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 22.1 | Summarize work completed | Project Lead | Against weekly objectives | |
| 22.2 | Document agent design decisions | AI Lead | Why this loop, why these limits | |
| 22.3 | Document failures/challenges | Everyone | Agent failures, unexpected behavior | |
| 22.4 | Collect evidence links | DevOps | GitHub commits, execution traces, ClickUp links | |
| 22.5 | Write individual contributions | Project Lead | Member, task, evidence | |
| 22.6 | Plan for Week 6 | Project Lead | What's next | |

---

### Week 5 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 10: "Autonomous Background Coding Agents" | pp. 187-204 |
| Huyen, *AI Engineering* | Ch. 6: "Planning"; "Agent Failure Modes and Evaluation" | pp. 281-300 |
| Lanham, *AI Agents in Action* | Ch. 11: "Planning: The essential tool" | pp. 273-288 |

---

## WEEK 6 (Oct 5 – Oct 9): Memory, State and Interoperability

### Task 23: State Management
**Primary Owner:** Application/Integration Lead
**Due:** Oct 9

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 23.1 | Model workflow/session state | App Lead | What state is tracked, when it updates | |
| 23.2 | Implement state persistence | App Lead | Store state between workflow steps | |
| 23.3 | Implement state cleanup | App Lead | When state is no longer needed | |
| 23.4 | Draw state model diagram | App Lead | States, transitions, triggers | |

---

### Task 24: Memory Implementation
**Primary Owner:** AI Engineering Lead
**Due:** Oct 9

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 24.1 | Choose memory use case | AI Lead | e.g., approved preference, case history, prior task result | |
| 24.2 | Design memory schema | AI Lead | What is stored, format, keys | |
| 24.3 | Implement memory read/write | AI Lead | Store and retrieve memory | |
| 24.4 | Document what is stored & why | AI Lead | Justification for each memory item | |
| 24.5 | Document access controls | QA Lead | Who can read/write memory | |
| 24.6 | Document retention & deletion | QA Lead | How long memory is kept, how it's deleted | |
| 24.7 | Demonstrate memory improves a task | AI Lead | Show before/after with memory | |

---

### Task 25: Integration / MCP-Style Interface
**Primary Owner:** Application/Integration Lead
**Due:** Oct 9

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 25.1 | Choose integration or define MCP interface | App Lead | External API integration OR document a capability as MCP-style | |
| 25.2 | Define capability, inputs, outputs | App Lead | Interface specification | |
| 25.3 | Define permissions & security boundary | QA Lead | What the integration can and cannot do | |
| 25.4 | Implement integration | App Lead | Working connection | |
| 25.5 | Test integration failure | QA Lead | What happens when external service fails | |

---

### Task 26: Week 6 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Oct 9

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 26.1 | Summarize work completed | Project Lead | Against weekly objectives | |
| 26.2 | Document memory/state decisions | AI Lead | What was stored, why, access controls | |
| 26.3 | Document failures/challenges | Everyone | Memory issues, integration failures | |
| 26.4 | Collect evidence links | DevOps | GitHub commits, integration tests, ClickUp links | |
| 26.5 | Write individual contributions | Project Lead | Member, task, evidence | |
| 26.6 | Plan for Week 7 | Project Lead | What's next | |

---

### Week 6 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 10: "Challenges and Limitations"; Ch. 11 (supplementary) | pp. 199-216 |
| Huyen, *AI Engineering* | Ch. 6: "Memory"; Ch. 10: "AI Pipeline Orchestration" | pp. 300-305, 472-474 |
| Lanham, *AI Agents in Action* | Ch. 8: "Implementing memory in agentic systems" | pp. 200-209 |

---

## WEEK 7 (Oct 12 – Oct 16): Evaluation, Observability and Guardrails

### Task 27: Final Evaluation Dataset
**Primary Owner:** QA/Security Lead
**Due:** Oct 16

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 27.1 | Design 30+ test scenarios | QA Lead | Normal, edge, incorrect-info, adversarial, tool-failure, unauthorized | |
| 27.2 | Define measurable criteria | QA Lead | Task completion, groundedness, tool selection, latency, safety | |
| 27.3 | Run full evaluation suite | QA Lead | Execute all 30+ scenarios | |
| 27.4 | Build results table | QA Lead | Scenario, criteria, result, pass/fail, notes | |
| 27.5 | Calculate metrics | QA Lead | Overall pass rate, per-category pass rate | |

---

### Task 28: Observability & Logging
**Primary Owner:** DevOps/Documentation Lead
**Due:** Oct 16

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 28.1 | Implement model call logging | DevOps | Log prompt, response, latency, tokens | |
| 28.2 | Implement retrieval logging | DevOps | Log query, results, documents used | |
| 28.3 | Implement tool call logging | DevOps | Log tool name, input, output, success/failure | |
| 28.4 | Implement agent trace logging | DevOps | Full decision loop with timestamps | |
| 28.5 | Create sample trace output | DevOps | Save to evidence/traces/ | |

---

### Task 29: Guardrails Implementation
**Primary Owner:** QA/Security Lead
**Due:** Oct 16

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 29.1 | Implement input validation | QA Lead | Reject malformed/injected inputs | |
| 29.2 | Implement output validation | QA Lead | Check model output format and content | |
| 29.3 | Enforce tool allow-list | QA Lead | Only approved tools callable | |
| 29.4 | Enforce agent iteration limits | QA Lead | Hard stop after max iterations | |
| 29.5 | Implement approval controls | QA Lead | Human approval before high-impact actions | |
| 29.6 | Test prompt injection resistance | QA Lead | Try to bypass guardrails, document results | |

---

### Task 30: Failure Catalogue
**Primary Owner:** QA/Security Lead
**Due:** Oct 16

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 30.1 | Document 5+ genuine failures | QA Lead | What happened, root cause | |
| 30.2 | Classify each failure | QA Lead | Type: retrieval, tool, agent, prompt, edge case | |
| 30.3 | Implement fixes | App Lead + AI Lead | Address each failure | |
| 30.4 | Re-test after fixes | QA Lead | Same scenarios, confirm improvement | |
| 30.5 | Document remaining limitations | QA Lead | What still fails, why, risk level | |

---

### Task 31: Week 7 Progress Report
**Primary Owner:** Project/Requirements Lead
**Due:** Oct 16

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 31.1 | Summarize work completed | Project Lead | Against weekly objectives | |
| 31.2 | Document evaluation results | QA Lead | Metrics, pass rates, key findings | |
| 31.3 | Document failures/challenges | Everyone | Evaluation failures, guardrail issues | |
| 31.4 | Collect evidence links | DevOps | GitHub commits, evaluation results, ClickUp links | |
| 31.5 | Write individual contributions | Project Lead | Member, task, evidence | |
| 31.6 | Plan for Week 8 | Project Lead | What's next | |

---

### Week 7 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 8: testing, maintainability, deployment; Ch. 9: "Golden Rules for Responsible AI Use" | pp. 153-170, 181-186 |
| Huyen, *AI Engineering* | Ch. 4: "Design Your Evaluation Pipeline"; Ch. 10: "Guardrails"; "Monitoring and Observability" | pp. 200-208, 451-472 |
| Lanham, *AI Agents in Action* | Ch. 10: "Employing evaluation for consistent solutions" | pp. 261-270 |

---

## WEEK 8 (Oct 19 – Oct 23): Hardening, Final Release and Demonstration

### Task 32: Final Hardening
**Primary Owner:** QA/Security Lead
**Due:** Oct 23

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 32.1 | Review all requirements | Project Lead | Verify every user story is met | |
| 32.2 | Review architecture for consistency | App Lead | Diagram matches implementation | |
| 32.3 | Review model/prompt behavior | AI Lead | Prompts are versioned, tested | |
| 32.4 | Review RAG pipeline | AI Lead | Corpus is documented, retrieval works | |
| 32.5 | Review tools and agent limits | AI Lead | All tools working, limits enforced | |
| 32.6 | Review memory/state | App Lead | Memory justified, state managed | |
| 32.7 | Run full test suite | QA Lead | All tests pass | |
| 32.8 | Fix critical defects | App Lead | Address blocking bugs | |
| 32.9 | Document known limitations | QA Lead | What still doesn't work and why | |

---

### Task 33: Final Report
**Primary Owner:** Project/Requirements Lead
**Due:** Oct 23

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 33.1 | Write Executive Summary | Project Lead | Problem, user, solution, result, limitation (~0.5 page) | |
| 33.2 | Write Problem Context & Requirements | Project Lead | Workflow, requirements, AI Boundary Matrix (~1 page) | |
| 33.3 | Write System Architecture | App Lead | Architecture, deterministic vs AI components (~1 page) | |
| 33.4 | Write Foundation Model & Prompt Engineering | AI Lead | Model rationale, prompt architecture, baseline eval (~1 page) | |
| 33.5 | Write Context Engineering & RAG | AI Lead | Corpus, chunking, retrieval, grounding, failures (~1 page) | |
| 33.6 | Write Tools & Agentic Workflow | AI Lead | Tool contracts, agent loop, limits, approval (~1 page) | |
| 33.7 | Write Memory, State & Interoperability | App Lead | State model, memory, integration (~0.75 page) | |
| 33.8 | Write Evaluation, Observability & Guardrails | QA Lead | Scenarios, results, failures, traces, guardrails (~2 pages) | |
| 33.9 | Write Software Engineering Quality | DevOps | Testing, config, code quality, deployment (~1 page) | |
| 33.10 | Write Results, Limitations & Reflection | Project Lead | What works, what doesn't, future work (~1 page) | |
| 33.11 | Compile references | Everyone | Consistent academic style, verified sources | |
| 33.12 | Compile appendices | Everyone | User stories, prompts, test tables, schemas, logs, AI log | |
| 33.13 | Team review & final edit | Everyone | Read full report, fix issues | |

---

### Task 34: Presentation & Demo
**Primary Owner:** Application/Integration Lead
**Due:** Oct 23

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 34.1 | Prepare slides | App Lead | 12-15 min presentation | |
| 34.2 | Section: Problem & AI justification | Project Lead | ~1-2 min | |
| 34.3 | Section: Architecture progression | App Lead | Model → RAG → Tools → Agent → Eval (~2 min) | |
| 34.4 | Prepare live end-to-end demo | AI Lead | Full successful workflow (~4 min) | |
| 34.5 | Prepare engineering evidence view | QA Lead | Retrieval trace, tool trace, or log (~2 min) | |
| 34.6 | Prepare failure/limitation demo | QA Lead | Show a real failure or controlled recovery (~2 min) | |
| 34.7 | Prepare guardrails explanation | QA Lead | Human approval boundaries, key lessons (~1-2 min) | |
| 34.8 | Practice run | Everyone | Full rehearsal with timing | |

---

### Task 35: Final Release
**Primary Owner:** DevOps/Documentation Lead
**Due:** Oct 23

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 35.1 | Create final tagged release | DevOps | Git tag: v1.0 or similar | |
| 35.2 | Update README.md | DevOps | Final description, setup instructions, how to run | |
| 35.3 | Verify .env.example | DevOps | All required variables listed | |
| 35.4 | Verify documentation is complete | DevOps | All docs/ folders populated | |
| 35.5 | Take final evidence screenshots | DevOps | Repo, ClickUp board, running application | |
| 35.6 | Compile ClickUp board | DevOps | All tasks marked done, all evidence linked | |

---

### Task 36: Week 8 Progress Report (Final)
**Primary Owner:** Project/Requirements Lead
**Due:** Oct 23

| # | Subtask | Owner | Description | Status |
|---|---|---|---|---|
| 36.1 | Summarize final week work | Project Lead | Against weekly objectives | |
| 36.2 | Document all final decisions | Everyone | What was changed, what was kept | |
| 36.3 | Document final known limitations | QA Lead | What remains, risk level | |
| 36.4 | Collect final evidence links | DevOps | Tagged release, final ClickUp state | |
| 36.5 | Write final individual contributions | Project Lead | Full 8-week summary per member | |

---

### Week 8 Required Reading

| Book | Chapters | Pages |
|---|---|---|
| Osmani, *Beyond Vibe Coding* | Ch. 5: "Understanding Generated Code"; Ch. 8: maintainability, deployment | pp. 97-106, 160-170 |
| Huyen, *AI Engineering* | Ch. 10: "AI Engineering Architecture" | pp. 449-474 |
| Lanham, *AI Agents in Action* | Ch. 11: "Applying planning, reasoning, evaluation" | pp. 288-296 |

---

## Quick Reference: Total Deliverables by Week

| Week | Tasks | Subtasks | Key Deliverables |
|---|---|---|---|
| 1 | 6 | 25 | Charter, User Stories, Boundary Matrix, Architecture Diagram, GitHub+ClickUp, Progress Report |
| 2 | 4 | 17 | Model Selection Note, Prompt Spec v1+v2, 10-case Evaluation, Progress Report |
| 3 | 4 | 16 | Corpus Register, RAG Architecture, Working RAG Pipeline, 15-case Evaluation, Progress Report |
| 4 | 4 | 19 | Tool Catalogue, 2+ Working Tools, Failure Test Evidence, Updated Architecture, Progress Report |
| 5 | 4 | 16 | Agent Architecture Diagram, Agent Task Contract, Working Agent, 3 Execution Traces, Progress Report |
| 6 | 4 | 16 | State Model, Memory Design Note, Working Memory, Integration/MCP Spec, Progress Report |
| 7 | 5 | 21 | 30+ Scenario Evaluation, Observability Evidence, Guardrails, Failure Catalogue, Progress Report |
| 8 | 5 | 21 | Tagged Release, Final Report (8-12 pages), Presentation, Final Evaluation, Final Progress Report |

**Total: 36 tasks, ~151 subtasks across 8 weeks**

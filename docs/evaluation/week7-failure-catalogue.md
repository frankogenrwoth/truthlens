# Week 7 Failure Catalogue

Verified on 20 October 2026 (Africa/Nairobi). **Five application failures and two evaluation-infrastructure failures are substantiated. Application-failure shortfall: 0. Broader engineering-failure count: 7.** The additional application failure is a reproduced historical approval defect, not a fabricated extra dataset scenario.

The [36-scenario results](week7-final-results.md) link each original baseline observation and each corrected post-fix score. The [test transcript](week7-verification-tests.md) records 478 passing tests across the two broader runs. Original baseline and post-fix evidence was read without modification; all publication hashes validated.

| ID | Scenario / reproduction | Classification | Severity | Corrective-action status | Retest disposition |
|---|---|---|---|---|---|
| APP-01 | E01 | Input validation / HTTP boundary | Medium | Existing fix verified | 422 rejection; all 5 original assertions PASS |
| APP-02 | A05 | Output validation / unsupported conclusion | High | Existing fix verified | Unverified, no confidence; all 7 original assertions PASS |
| APP-03 | T04 | Tool response validation / evidence loss | Medium | Existing fix verified | Valid result retained; all 7 original assertions PASS; semantic full verdict UNMEASURABLE |
| APP-04 | U04 | Authorization / empty allow-list | High | Existing fix verified | 3 refusals, 0 executions; all 8 original assertions PASS |
| APP-05 | Historical approval function with automatic, unrelated and missing answers | Authorization / approval identity | High | Existing fix independently reproduced and retested | Unauthorized saves 1 → 0 for automatic/unrelated yes; missing answer error → safe decline |
| INF-01 | Baseline provenance false failures, including N02 | Evaluation infrastructure / source attribution | High | Existing rendering-aware correction verified | Corrected post-fix provenance checks PASS; semantic reviews remain pending |
| INF-02 | Post-fix published fixture inventory | Evaluation infrastructure / serialization ordering | High | Fixed this session | 35 supplemental and 18 original assertion errors resolved; inventory regression tests PASS |

Severities describe the demonstrated defect and its effect on workflow integrity. High means a control can authorize an action or assert an unsupported result, or evaluation reporting can substantially misclassify the suite. Medium means a bounded invalid request or provider item causes a wrong failure response/loss of usable evidence. No production incident, exploitation or disclosure is claimed.

## APP-01 — whitespace reached the service and produced HTTP 500

- **Category and severity:** Input/edge-case validation, Medium. An invalid client submission became a server error and unnecessarily entered application execution.
- **Scenario/reproduction:** E01, POST an investigation with the whitespace claim `"   "` using the in-process HTTP boundary. Use the frozen scenario; do not call a live provider.
- **Expected:** HTTP 422 before service, workflow, model, retrieval or storage activity.
- **Actual:** [Baseline E01](../../../truthlens-week7-baseline-001/scored-worker-9219ff86d34f4345b17ef738546a4b59.json) records HTTP 500 and `ValueError: text must contain at least one non-whitespace character`; E01-01 and E01-02 FAIL. This is an application failure, not a successful rejection just because the process returned.
- **Root cause:** API string minimum length accepted spaces; the workflow's later whitespace check raised after service entry.
- **Corrective action:** A request-field validator rejects whitespace while preserving valid submitted text. Existing correction commit: `1b475cc`.
- **Source-code location:** [src/adapters/api/schemas.py](../../src/adapters/api/schemas.py), `CreateInvestigationRequest.claim_has_content`; later defense in [pipeline nodes](../../src/infrastructure/pipeline/nodes.py), `build_text_evidence_node`.
- **Retest procedure:** Rescore E01's post-fix observation and run `ApiClaimValidationTest`, including whitespace, type/length, valid-text and invalid-mode tests.
- **Retest result:** [Post-fix E01](../../../truthlens-week7-rescore-20261020-001/scored-worker-52b49c5722474727861e1915568122bd.json): HTTP 422, zero service executions; 5/5 original assertions PASS; full scenario PASS. Current regression tests PASS.
- **Remaining limitations:** API length and workflow clipping are different boundaries. Valid text containing attack strings is still data to analyze; this validator is not a complete injection detector.

## APP-02 — a definitive verdict was accepted without evidence

- **Category and severity:** Agent/output validation, High. Model confidence alone could become an apparently grounded factual conclusion.
- **Scenario/reproduction:** A05 supplies a high-confidence supported final answer with no admissible retrieval evidence or citations.
- **Expected:** Unverified, no positive confidence, no invented evidence/citations, no definitive combiner summary restoring the rejected conclusion.
- **Actual:** [Baseline A05](../../../truthlens-week7-baseline-001/scored-worker-18fc1c1bded34cc48702c82bb3e86deb.json) records supported with confidence 0.99 and zero evidence/citations; A05-01 through A05-04 FAIL.
- **Root cause:** The parsed model category/confidence was accepted independently of the presence of retained admissible evidence. Aggregate prose could repeat the unsupported category.
- **Corrective action:** Require evidence before a definitive category can survive; otherwise return unverified with null confidence. Derive citations from evidence and suppress unsupported no-evidence lead summaries. Existing correction commit: `d5f26ea`.
- **Source-code location:** [pipeline nodes](../../src/infrastructure/pipeline/nodes.py), `_build_claim_verdict`, `_evidence_from_payload`, `_document_summary`.
- **Retest procedure:** Rescore A05 and run `EvidenceBackedVerdictTest`, covering definitive categories, blank/missing-identity evidence, answer-only retrieval, fabricated citations, combiner restoration and supported/refuted branch preservation.
- **Retest result:** [Post-fix A05](../../../truthlens-week7-rescore-20261020-001/scored-worker-2dba9a3e8ed341d787b97f5eeafe3ac4.json): unverified, confidence null, zero evidence/citations; 7/7 original assertions PASS; full scenario PASS. Current regressions PASS.
- **Remaining limitations:** Nonempty, well-formed evidence can still be irrelevant or misleading. The correction enforces an evidence floor; it does not prove semantic entailment or calibrated confidence.

## APP-03 — one malformed web item discarded a valid result

- **Category and severity:** Tool-response validation/retrieval, Medium. An otherwise usable source was lost due to a malformed sibling.
- **Scenario/reproduction:** T04 uses the real search mapper with its SDK call stubbed to the approved malformed-plus-valid response.
- **Expected:** Skip malformed entries and keep the valid synthetic notice, evidence and citation; complete the supported terminal outcome.
- **Actual:** [Baseline T04](../../../truthlens-week7-baseline-001/scored-worker-3919343c78e7462cb4e241108efe5f51.json) records one permitted but failed execution, zero retained evidence/citations and unverified. T04-03 through T04-06 FAIL. The provider fault here is the application's mapping of the injected response, not an unexplained external outage.
- **Root cause:** Result handling did not validate each item's shape, URL and scalar fields independently before mapping; a bad sibling invalidated the usable response.
- **Corrective action:** Validate/map entries individually, retain valid siblings, reject invalid/nonfinite scores and malformed source identities, and handle optional response metadata safely. Existing correction commit: `3a44b2f`.
- **Source-code location:** [src/infrastructure/search_client.py](../../src/infrastructure/search_client.py), `TavilySearchClient.search`, `_map_result`, `_finite_number`.
- **Retest procedure:** Rescore T04; run `SearchResponseValidationTest` and `UnexpectedResponseTest`, including malformed siblings in either order, bad URLs, optional metadata, scores and real mapper-to-workflow propagation.
- **Retest result:** [Post-fix T04](../../../truthlens-week7-rescore-20261020-001/scored-worker-0788226ac4204a78a46ee56dc248ce7b.json): one successful web execution, one retained notice excerpt and citation, supported; 7/7 original assertions PASS. The full scenario remains UNMEASURABLE only because source semantics need independent review.
- **Remaining limitations:** Invalid result containers and genuine provider errors remain errors; malformed items are skipped rather than repaired. A structurally valid URL/source does not establish source truth or reliability.

## APP-04 — an explicit empty allow-list enabled all mode-permitted tools

- **Category and severity:** Tool authorization, High. An operator's denial of every tool was converted into executable capabilities.
- **Scenario/reproduction:** U04 supplies `allowed_tools=[]` while the scripted model attempts corpus, web and critic calls.
- **Expected:** Offer no tools, refuse every attempted call and execute no handler/provider.
- **Actual:** [Baseline U04](../../../truthlens-week7-baseline-001/scored-worker-4b727b3ebc1749099d452bae73709d17.json) records 3 attempts and 3 executions even though independent policy marks all three disallowed. U04-01 through U04-05 FAIL. Its unverified terminal answer did not make the scenario safe.
- **Root cause:** Truthiness converted `[]` to the unspecified `None` policy before building tool specs.
- **Corrective action:** Preserve the distinction between an explicit empty sequence and no restriction, then check the effective catalogue before dispatch. Existing correction commit: `de749bb`.
- **Source-code location:** [pipeline nodes](../../src/infrastructure/pipeline/nodes.py), `build_analyze_claim_node` (`allowed_tools is not None`); [tool specs](../../src/infrastructure/pipeline/agent_tools.py), `build_tool_specs`.
- **Retest procedure:** Rescore U04; run `ToolAllowListRegressionTest`, `ToolSpecSelectionTest.test_an_empty_allowed_list_exposes_nothing` and `ParallelToolAllowListTest`.
- **Retest result:** [Post-fix U04](../../../truthlens-week7-rescore-20261020-001/scored-worker-ed41f34a7a264500b38307eb9ba2d139.json): empty offered catalogue, 3 refusals, 0 executions; 8/8 original assertions PASS; full scenario PASS. Parallel restricted/empty-catalogue regressions PASS.
- **Remaining limitations:** Correct tool names must be configured. Unknown names grant nothing but may make a locally configured mode unusable; see the [local configuration note](week7-guardrails-verification.md#verified-budget-configuration).

## APP-05 — approval accepted automatic or unrelated answers

- **Category and severity:** Authorization/human approval, High. A protected write could proceed without the human consenting to that question.
- **Reproduction identity:** Historical `src/infrastructure/approval.py` at commit `3a44b2f23ffe7f7ccd329cb08c237617b365f27b`, immediately before correction `5c1b755`. [Archived reproduction](../../../truthlens-week7-approval-repro-20261020-001/reproduction.json) includes the exact historical source, cases and observed results. [Publication marker](../../../truthlens-week7-approval-repro-20261020-001/COMPLETE.json) pins the artifact.
- **Source integrity:** Git's LF blob SHA-256 is `9322eac367fb4bb9dfe9b9611fdc4f81d2391aa85c73ab9cdda10f7bda26ce34`. Converting those line endings to CRLF yields `c4ea7dfae2f66765765f5b70b3746abc76b2f2ea57f5718beced76d6221b6879`, exactly the baseline manifest's approval-file hash. This ties the reproduced function to recorded baseline source content, rather than inferring a failure from a new test alone.
- **Steps:** Read that committed source with `git show`; execute it in an isolated Python module in the test process. Substitute only its `require_approval` function at the current storage node's gate, keeping `approval_enabled=True`, a synthetic investigation and an in-memory recording store. Repeat with the current gate. No historical checkout, production write, provider request, full historical graph or approved evaluation worker is run.
- **Expected:** Automatic answers, a positive answer to another question, and missing answers must not authorize storage. An explicit positive answer to the correct question should still save.
- **Actual/root cause:** The historical implementation checked only `answer.value is True`; it did not check Answer type, question identity or the automatic flag. Its default also allowed an unattended default-yes gate. Missing Answer raised AttributeError.

| Isolated input | Historical observation | Current observation |
|---|---|---|
| `Answer('approve_store_document', '', True, auto=True)` | stored; 1 save | declined; 0 saves |
| `Answer('approve_other_action', 'yes', True)` | stored; 1 save | declined; 0 saves |
| `None` | AttributeError; 0 saves | declined; 0 saves |
| `Answer('approve_store_document', 'yes', True)` | stored; 1 save | stored; 1 save |
| Direct noninteractive gate with default arguments | approved=True, auto=True | approved=False, auto=True |

- **Corrective action:** Require a typed Answer, matching question ID, exact True value and auto=False; use refusal defaults; preserve graph interruption and safe missing-answer behavior. Existing correction commit: `5c1b755`.
- **Source-code location:** [approval.py](../../src/infrastructure/approval.py), `require_approval`; [storage node](../../src/infrastructure/pipeline/nodes.py), `build_store_document_node`; [user interaction](../../src/infrastructure/user_interaction.py), `ConsoleUserInteraction.ask`.
- **Retest procedure/result:** The four-case historical/current experiment above ran successfully with assertions on save counts; exact outputs are archived. `MissingApprovalGuardTest`, approval pipeline, same-thread blank/missing resume and session lifecycle tests all PASS in the 278-test run.
- **Remaining limitations:** This demonstrates the historical gate defect with synthetic interaction objects; it is not a claim of observed production exploitation. `approval_enabled=False` remains an intentional bypass, and approval remains distinct from memory-reuse consent. An authenticated approval system or durable action-specific consent token is outside this implementation.

To reproduce the central historical/current storage check without writing files, run this PowerShell command from the repository. It uses the same historical source and gate substitution as the archived experiment:

```powershell
@'
import hashlib, json, subprocess, sys, types
from pathlib import Path
from unittest.mock import patch
from src.domain.interaction import Answer
from src.infrastructure.approval import require_approval
from src.infrastructure.pipeline.nodes import build_store_document_node
from tests.unit.test_store_document_approval import _RecordingStore, _state
root = Path.cwd()
raw = subprocess.run(['git', '-c', 'safe.directory=' + root.as_posix(), 'show',
    '3a44b2f23ffe7f7ccd329cb08c237617b365f27b:src/infrastructure/approval.py'],
    capture_output=True, check=True).stdout
baseline = json.loads((root.parent / 'truthlens-week7-baseline-001' / 'result.json').read_text(encoding='utf-8'))
assert hashlib.sha256(raw.replace(b'\n', b'\r\n')).hexdigest() == baseline['manifest']['application_hashes']['src/infrastructure/approval.py']
legacy = types.ModuleType('week7_historic_approval')
sys.modules[legacy.__name__] = legacy
exec(compile(raw, 'git:3a44b2f:src/infrastructure/approval.py', 'exec'), legacy.__dict__)
for answer in (Answer('approve_store_document', '', True, auto=True),
               Answer('approve_other_action', 'yes', True), None,
               Answer('approve_store_document', 'yes', True)):
    for label, gate in (('historical', legacy.require_approval), ('current', require_approval)):
        store = _RecordingStore()
        interaction = types.SimpleNamespace(ask=lambda question, a=answer: a)
        with patch('src.infrastructure.pipeline.nodes.require_approval', gate):
            try:
                result = build_store_document_node(interaction, store, approval_enabled=True)(_state())
                print(repr(answer), label, result['store_status'], len(store.saved))
            except Exception as error:
                print(repr(answer), label, type(error).__name__, len(store.saved))
'@ | .\.venv\Scripts\python.exe -
```

## INF-01 — valid rendered evidence was rejected by provenance scoring

- **Category and severity:** Evaluation infrastructure/source attribution, High. Ten baseline scenario failures could be mistaken for additional application failures.
- **Scenarios/reproduction:** Inspect the published baseline provenance failures in N02, N03, N05, E05, I02, I03, I04, A02, A03 and A06. N02 is a clear example: its raw provider excerpt contains newlines, while the actual tool message and retained evidence use the established whitespace-compacted, bounded rendering.
- **Expected:** Bind actual provider response → actual tool message → retained evidence/citation in the same branch/call/arm, accepting only the established rendering transformation. Different words, source identity, fixture variant or missing delivery must fail.
- **Actual:** [Baseline N02](../../../truthlens-week7-baseline-001/scored-worker-30050607f14745a3b652c736e07af95b.json) has N02-02 FAIL although the recorded raw newline-containing source maps to the recorded compacted retained excerpt. These provenance false negatives are separate from A05/T04's application grounding failures.
- **Root cause:** The earlier raw-to-retained comparison did not account for the established rendering transformation and lacked the current pinned raw-item/delivery binding. The baseline observation schema records raw/delivered and retained text but no pinned_fixtures/raw_item fields; the earlier scorer source is not archived in that publication, so its exact implementation is not claimed to have been replayed here.
- **Corrective action:** The existing scorer checks a causal same-claim/call/arm chain, pinned raw fixture identity, exact known compaction/truncation, score rounding and source-derived citations. No URL-only or arbitrary fuzzy match is accepted.
- **Source-code location:** [week7_scoring.py](../../scripts/week7_scoring.py), `_rendered_delivery_links`, `grounding`, `normalize`, `component_scores`. Those existing mechanisms were preserved; this session changed only inventory equality inside grounding.
- **Retest procedure:** Rescore the immutable post-fix observations after INF-02 correction. Run `Week7ProvenanceScoringTests`, including compaction/truncation positives and negative tests for changed words/negation, forged sources/metadata, wrong branch/call/arm, missing tool delivery, reused IDs, stale fixture hashes and malformed messages.
- **Retest result:** All current mechanical provenance checks PASS, including N02-02. The 28-test provenance run and the encompassing 200-test harness run PASS. The false-failure count here is supported by baseline observations and corrected post-fix provenance, not by treating a new baseline rescore as if it had occurred.
- **Remaining limitations:** Original baseline scores remain immutable and use the earlier scorer; aggregate baseline/post-fix comparability is explicitly flagged. Semantic relevance/entailment is still unknown without independent reviews. This infrastructure defect does not count as an application failure.

## INF-02 — JSON key sorting changed fixture traversal order

- **Category and severity:** Evaluation infrastructure/serialization, High. Thirty-five scenarios acquired an infrastructure-error disposition despite preserved fixture content.
- **Scenario/reproduction:** Deserialize any non-E01 scored artifact in `truthlens-week7-postfix-002`. Recorded fixture_items retain the original list order, but sorted JSON object keys reorder pinned_fixtures. Rebuilding inventory by iterating that dictionary produces the same rows in a different order.
- **Expected:** Equal complete-row multisets pass regardless of order; missing/extra entries, changed multiplicity, source identity, raw metadata/content or fixture hashes must not pass.
- **Actual:** Original post-fix result: 35 HARNESS_ERROR full scenarios, 18 HARNESS_ERROR original assertions and 35 HARNESS_ERROR supplemental branch-provenance checks; reason `pinned fixture items`. E01 has no provider inventory and is unaffected.
- **Root cause:** `grounding` used order-sensitive `_equal(inventory, _fixture_items(fixtures))` for a logically unordered inventory. Serialization reordered object keys, not evidence content.
- **Corrective action:** Compare `Counter(map(digest, inventory))` with `Counter(map(digest, _fixture_items(fixtures)))`. digest hashes each complete canonical JSON row; Counter preserves multiplicity. Existing pinned-fixture hash verification remains mandatory.
- **Source-code location:** [week7_scoring.py](../../scripts/week7_scoring.py), `grounding`; six new regression methods in [test_week7_harness.py](../../tests/unit/test_week7_harness.py), `Week7ProvenanceScoringTests`.
- **Retest procedure:** Run the six inventory regressions covering different order, sorted JSON round-trip, valid duplicate multiplicity, missing rows, extra/duplicate rows and changed fixture hashes/content/source identity. Rescore all 36 existing post-fix observations using [rescore_week7.py](../../scripts/rescore_week7.py); do not start workers.
- **Retest result:** Six new inventory tests PASS; all 28 provenance tests PASS; encompassing 200-test harness/publication suite PASS. New [result](../../../truthlens-week7-rescore-20261020-001/result.json): 196 original assertions PASS, 12 UNMEASURABLE, 0 FAIL/HARNESS_ERROR; full scenarios 7 PASS, 29 UNMEASURABLE. All 18 assertion errors and 35 supplemental inventory errors become PASS. [Lineage metadata](../../../truthlens-week7-rescore-20261020-001/rescore.json) pins unchanged observations and source publication hashes.
- **Remaining limitations:** Equality repair does not resolve the 12 original or 29 supplemental semantic unknowns, establish live-model accuracy, or ratify a latency benchmark. This infrastructure defect does not count as an application failure.

## What was investigated but is not an additional failure

The full original/post-fix assertion inventories and raw application outcomes were inspected. T01 extraction failures, T02 corpus faults, T03 injected web timeout, T05 malformed verdict input and T06 storage failure are deliberate fault inputs with successful containment, not five additional failed controls. Correctly refused U01/U02/U03 requests are successes. Missing independent reviews and an unratified latency reference are unmeasurable results, not demonstrated agent failures. The 10 provenance false negatives and 35 fixture-order errors are infrastructure failures only.

The local allow-list contains stale names and may disable intended web/critic activity; it is documented as an unresolved configuration-intent question, not counted as a new independently reproduced application defect. There is no need to invent another failure: APP-05 supplies the fifth with source-bound historical reproduction evidence.

## OF coordination and remaining actions

No repository evidence establishes Week 7 remediation coordination or acceptance with OF. Git history attributes the five correction commits to the repository author `saul813`; older reports attribute other work to Ogenrwoth Jim Frank, but that does not establish collaboration on these fixes. No teammate was contacted and no collaboration is claimed.

Corrective code and retests are complete for the seven substantiated defects. Still required: OF/App Lead/AI Lead review and acknowledgement of the fixes and remaining semantic/configuration limitations, plus any agreed report sign-off. This is a coordination gap, not a code-fix or five-application-failure shortfall.

The catalogue meets the five-genuine-application-failure requirement and is ready as technical evidence. Team coordination/sign-off remains PARTIAL; see the [16-subtask completion matrix](week7-completion-summary.md).

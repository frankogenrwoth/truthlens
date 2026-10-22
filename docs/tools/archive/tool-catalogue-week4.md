# TruthLens — Tool Catalogue

**Module:** BSE4104 — Emerging Trends in Software Engineering
**Week:** 4 — Tools and Function Calling

---

## 1. What this system does, and why it needs tools

TruthLens checks whether a claim is true. It does not answer from the model's own memory, because a
model that has merely read a law in its training data can misremember it, and it cannot tell you
where an answer came from. So before TruthLens reaches a verdict, it goes and collects evidence.

The tools are how it collects that evidence. Each tool is a clearly defined capability with a
written contract: what it is for, what it accepts, what it returns, who is allowed to use it, and
what happens when it goes wrong. Nothing happens in the system that is not written down here.

## 2. The tools

TruthLens currently has **two tools**. Both are for gathering evidence. Neither of them changes
anything in the world.

| Tool | What it does | Who may use it |
|---|---|---|
| **Web search** | Looks up information about a claim on the public internet | Anyone, unless the run is restricted to the internal library |
| **Library search** | Looks up information in the team's own collection of Ugandan laws | Anyone, unless the run is restricted to the internet |

Both tools can be used together, or either one can be used on its own. Which combination is
permitted is decided by the person or system that starts the run, never by the AI itself.

## 3. How permissions work

The system has three ways of running an investigation, and each one decides which tools are handed
over:

- **Grounded** — both tools are available. The claim is checked against the internal library
  *and* the internet.
- **Internet only** — only the web search tool is available. The internal library is switched off
  entirely, so the run cannot quietly lean on it.
- **Library only** — only the library search tool is available. Nothing reaches the internet.

The choice is made once, at the start, by whoever asked for the investigation. The AI has no
authority to grant itself a tool it was not given.

This is enforced in two separate places, deliberately. Before the investigation even starts, any
tool that has not been permitted is left out of the process altogether, so it is never even
present. And at the moment of use, every tool independently checks again whether it is allowed,
and refuses if not. Either check alone would be sufficient; both together mean a mistake in wiring
the system up still cannot leak a restricted source.

When a tool refuses, it refuses *before* contacting anything. No search is sent, no data leaves the
system, and the attempt is recorded as a refusal rather than quietly ignored.

## 4. Web search tool

**What it is for.** Finding out what is publicly said about a claim, so the verdict can be checked
against something outside the model.

**What it accepts.** The claim being checked. Alongside it, the caller may set how thorough the
search should be, how many results to bring back, and whether the search service should also return
a short written summary. All of these are optional — sensible defaults are applied when they are
left out, so a caller can use this tool with nothing more than a claim.

**What it returns.** The list of results found. Each result carries a title, a web address, the
relevant passage of text, a relevance score, and where available the publication date and an
identifier assigned by the search service. When a summary was requested, that summary is returned
as well and is held for use in the final assessment.

Every result keeps its web address, because a piece of evidence the user cannot trace back to its
original source is not usable as evidence. Anything that comes back without a usable web address is
discarded rather than shown.

**What happens when it goes wrong.**

- *Not permitted for this run* — the tool refuses and nothing is searched for.
- *The claim is blank or only whitespace* — the tool rejects it as invalid input. Searching for
  nothing is not a meaningful request.
- *The search service is unreachable, slow, or returns something unexpected* — the investigation
  carries on without internet evidence rather than collapsing. The system degrades to working with
  the internal library alone, and says so, rather than pretending it found nothing.
- *The service is not configured at all* — this is caught when the system starts, not halfway
  through an investigation, so it cannot surprise anyone mid-run.

The distinction here matters and is worth stating plainly: **being forbidden is treated very
differently from being broken.** A refusal is a decision and is always respected. A service outage
is a technical accident and is absorbed, because losing the internet should not mean losing the
whole investigation.

## 5. Library search tool

**What it is for.** Finding the relevant wording in the team's own collection of Ugandan
legislation, so that a verdict rests on an approved, traceable source rather than on general
knowledge.

**What it accepts.** A search phrase, which in practice is the claim itself. The caller may also
indicate how many passages to return; otherwise a sensible default applies.

**What it returns.** The passages from the library that most closely match the search phrase,
ranked so the closest match comes first. Each passage carries a title, the name of the source it
came from, its web address or reference where one exists, the text of the passage, a similarity
score, and the descriptive details recorded against that source when it was added to the library.

Those details are what make the result citable. They are the reason a verdict can say *this is
where the answer came from* rather than simply asserting something.

**What happens when it goes wrong.**

- *Not permitted for this run* — the tool refuses and the library is never opened.
- *The search phrase is blank* — no passages are returned. This is not treated as an error; there
  is simply nothing to look for.
- *The library has not been built yet, or the search file is missing* — no passages are returned
  and the system says so.
- *The library is empty* — no passages are returned.
- *The library was built using a different method of understanding language than the one currently
  in use* — this is the important one. Comparing a new question against an old library would
  produce confident, meaningless scores, so the system detects the mismatch and returns nothing
  rather than returning something wrong. It is better to admit it cannot search than to return
  results that look right and are not.

Unlike the web search tool, this one does not fail loudly on a retrieval problem. A problem simply
produces no evidence, and a later stage of the system responds by declining to assert a verdict.
When the system has nothing to support a claim, saying "I cannot confirm this" is the correct and
honest outcome, not a failure to be hidden.

## 6. How the tools are used

The tools are not free-floating. They are attached to fixed steps in the investigation, and the
steps that run are decided by the chosen mode.

In a grounded investigation the claim is first read and understood, then the internal library is
searched, then the internet is searched, then a verdict is drafted from everything collected, and
finally the result is presented.

An internet-only investigation skips the library step. A library-only investigation skips the
internet step. Nothing else changes.

Each step taken is recorded, so it is always possible to look back at a finished investigation and
see exactly which tools were used, in what order, and how many times.

## 7. What is not yet built

Stated openly, so the boundary between what works and what is planned is clear:

| Not yet built | What this means |
|---|---|
| **A tool that changes something** | Both current tools only read. Neither records, sends, or modifies anything. |
| **A human approval step** | There is currently nothing in the system significant enough to need approval, so no approval gate has been built. One is needed the moment a tool is able to cause an outside effect. |
| **The AI choosing which tool to use** | The steps are fixed in advance. The AI decides what to say, not what to look up. Whether it should be allowed to choose is a question still to be settled, not a current capability. |
| **Automatic blocking by tool name** | The list of permitted tools is recorded as a setting and read by a person, but it is not what enforces restrictions at runtime. The chosen mode is what enforces them. The two should eventually be made to agree. |
| **Formal validation of tool input** | Bad input is caught by simple checks in the code, not by a formal validation system. |

## 8. Testing

Nine tests cover the tool layer, and all of them pass.

**Permissions are refused correctly.** Three tests confirm the right tools are refused under each
mode, and two more confirm that permission is granted when it should be.

**Restrictions actually hold.** In every refusal test, the check is not only that an error was
raised, but that the search was never actually sent. This distinction is the point: it proves the
tool stopped the request before anything left the system, rather than catching it afterwards.

**Each mode uses only the tools it should.** Three tests run a full investigation in each mode and
confirm that the permitted source contributed evidence and the forbidden one contributed nothing
at all.

**Failures are handled as described.** A further test confirms that when internet results come
back, they are added to what the library search already found, rather than replacing it.

---

**In summary.** The system has two retrieval tools, both permission-gated, both read-only, both
fully documented and tested. The path to adding a tool that can cause an outside effect is
deliberately still closed, and the approval control that must accompany it has not yet been built.

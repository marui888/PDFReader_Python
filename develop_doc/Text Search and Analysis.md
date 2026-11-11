# Text Search and Analysis

Open **View → Text Search and Analysis**. On its first opening, the dock is
tabified with Annotations. Drag its title to split the docks or float it.

The tabs are Text, Syntax and Test; first opening selects Syntax. Text contains
the original complete Text Search page formerly in Annotations, including its
conditions, query files/history, asynchronous search and result navigation.
Text result clicks also restart blinking for the current result without a
second scroll or history entry. A new result or another session locates normally.

## Syntax

Choose Current Page or Document, select one or more structures, then Search.
The Structures dropdown beside Scope offers All, None and six independently
checkable rules. Selection changes do not rerun a search or alter existing
results; Search applies the selection. None yields an empty selection and
Search asks for at least one rule. Reset restores All.
Selections use OR. One result represents one sentence, even when several verb
chains or structures match. Click a result to navigate and blink temporary
markers; this does not create annotations. General Info and Sentence Info are
switched manually.

Each Syntax result has an independent Export checkbox. Checkbox clicks do not
locate results. Click the other columns to locate; clicking the same result
again in the same session restarts the blink without scrolling or adding a
history entry. If a single-page view has since moved away, the repeated click
does not change pages or draw a marker over the wrong page.

Check results and use Export Debug Info beside Reset to save one UTF-8 Markdown
file. It includes the query-time PDF path, scope, selected rules, model/rule
versions, complete Sentence Info, and editable error-analysis sections. Changing
query controls after a search does not change the exported query provenance.
Checks are cleared with results on Reset, a new search, file switch or save.
Export is disabled while analyzing or when no result is checked.

Supported initial structures: would/could/might/will + have + past participle,
and progressive structures, including progressive passive and perfect
progressive. Would/could/might matches are candidates, not semantic judgments
that a sentence is counterfactual. Will-perfect is a separate category. This
version does not attempt every use of the English subjunctive.

### 拖后单身狗 (postposed participle)

An experimental built-in complex rule finds nominal expressions followed by
past-participial modifiers. Numeric nominals such as "six million sold" are included.
The strict terminal rule allows preceding adverbs/negation ("not taken",
"already made") and stranded verb endings ("not referred to"), but rejects
following components within the modifier ("conducted over two years",
"discussed yesterday", "chosen by the board", "referred to in the report").
An outer finite predicate, as in "the road not taken led ...", is not a
modifier-internal continuation and does not disqualify the candidate.
Infinitival modifiers ("to be done", "to get started") are excluded even when
their final word is VBN. The exclusion examines the candidate's preceding
auxiliary chain, not every occurrence of to in the sentence. A trailing
prepositional to in "books not referred to" remains allowed. PP-context
fallbacks require a compatible modifier/clause dependency; a candidate itself
tagged as an object cannot be rescued by that fallback (e.g. the misparsed
predicate won in "Whoever had ... at the end won").

The first layer follows nominal modifier dependencies. Supplementary rules
handle a small explicit participial-adjective vocabulary (such as "unseen"),
past-tense tag errors supported by separate finite clauses, PP-object contexts,
and a narrow stranded-preposition fallback. The Matches/Sentence
Info output identifies the nominal, head noun, modifier, recognition layer and
reason. These heuristics can still produce false positives or miss examples.
Finite predicates, explicit relatives and relatives with their own subjects
are excluded. A relation label such as relcl alone does not imply exclusion.
An explicit subject/predicate parse is not overturned just because another
copula follows. That broad recovery branch has been removed. Copula-boundary
checks include existential there (expl / EX), as well as ordinary subjects,
so "Jobs realized there was ..." remains a predicate plus a complement clause.
The separately bounded noun-phrase fragment and stranded-ending exceptions
remain for the explicitly supported phrase inputs.

Syntax and Test use exactly the same detector. The example menu and Run
Examples include the eight supplied positives and three supplied negatives,
plus additional contrasts. "Matching structures" counts matching verb chains
and nominal-modifier occurrences; a sentence can contain several structures.
The rule is implemented in code; no rule editor or JSON rule engine is added.

Only PDF body text is extracted. No OCR or annotation text is included. Reading
order is approximate, especially in multi-column layouts. Sentences do not span
pages. Unsaved changes to body content must be saved before analysis. Saving,
reopening, switching files, or changing body content invalidates results.

## Test

Paste English, choose an example, or use PDF Selected Text, then Analyze.
Sentences, Tokens and Matches expose the same engine used by Syntax.
Run Examples compares built-in positive/negative examples with expected labels.
POS/dependency output is model prediction, not an infallible grammar judgment.

## Dependencies and execution

The current development environment uses spaCy 3.8.18 and en_core_web_sm 3.8.0.
The model is installed separately from requirements.txt:

```powershell
python -m pip install -r requirements.txt
python -m spacy download en_core_web_sm
```

Model loading and analysis run in a lazy child process. It retains the model
between successful requests. A Qt coordinator forwards plain records, progress,
errors and cancellation. Cancellation can terminate a busy child; the next
request starts a fresh process and reloads the model. No native PDF/spaCy object
crosses the process boundary. NER is disabled because these rules do not use it.
This change does not add an EXE build or configure model bundling.

Non-GUI regression checks (no reader startup):

```powershell
python -B -m unittest discover -s tests -v
```

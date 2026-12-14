#lenex_reader
Convert individual swimming results from LENEX XML, including Omega Timing
exports, into Italian Wikipedia tables saved in swimming_results.txt.
The project grew out of editing swimming-event pages: generating the result
tables manually takes time, so this script provides a starting point for them.
Run
Only Python's standard library is needed. From the repository directory:
python3 main2_0.py
Enter the path to your .lef or other plain XML LENEX file when prompted.
The script writes swimming_results.txt in the current directory, replacing
that file if it already exists. Copy the generated wikitext into Wikipedia's
source editor and review it before publishing.

main2_0.py includes round-specific tables, qualification highlighting and medal
templates. main.py retains the earlier basic table format. Both use the same
result reader and numeric time sorting.

For a reproducible demo, run either script and enter:
tests/fixtures/results.lef
The fixture uses invented swimmers and times, not real meet results.
Result handling
- Times are compared as integer hundredths, not formatted text. A time of
  00:02:00.00 therefore sorts before 00:10:00.00.
- The standard HH:MM:SS.ss format and legacy MM:SS.ss input are accepted.
- Missing times, NT, zero placeholders and malformed times are retained
  without a position. Malformed times produce a warning instead of discarding
  the rest of the file.
- DSQ, DNS, DNF, SICK, WDR, EXH and other non-empty status codes are
  shown in the notes column. These rows receive no position, medal or Q.
- Missing lane/heat fields do not cause a swimmer to disappear. Standard
  heatid references are resolved through the event's HEATS collection;
  legacy direct heat attributes remain supported.
- Equal valid times receive competition ranks, such as 1, 2, 2, 4, while
  retaining source order within a tie. A tie across a qualification cut-off
  is left unmarked rather than decided by row order.
The parsing rules follow the
LENEX 3.0 technical documentation.
Tests
python3 -m unittest discover -s tests -v
The regression suite exercises both scripts, including minute/hour boundaries,
missing and malformed times, statuses, ties, heat references and table columns.
Limits and next steps
- This is a reader for individual, single-meet swimming results. Relay results,
  compressed LENEX archives and multi-meet aggregation are not supported.
- Positions are inferred from valid times, not official age-group rankings.
  Qualification limits and final medal templates remain round-based heuristics;
  check the competition's rules, A/B finals, age groups and official results
  before using them on Wikipedia. A Q is not confirmation from the source.
- Keep improving the separation of parsing and command-line code. Shared result
  handling is in lenex_results.py; table rendering is in wikitext.py.
- Generate the complete Italian wikitext for a single event page.

## Athlete-name overrides for batch export

Pass a JSON config with `--config` to `export_wikipedia.py`. In its `athletes`
object, use the athlete IDs from the generated `athlete_names.json`:

```json
{"athletes": {"123": "Correct Name", "456": {"page": "Name (nuotatore)", "label": "Name"}}}
```

Use `{"page": "", "label": "Name"}` to display a name without a Wikipedia link.
Page titles should be plain text, without `[[...]]` or other wikitext.
Malformed mappings and unknown fields produce an error before any pages are
written. IDs absent from the meet produce a warning in `review_report.json`;
this allows a reviewed name mapping to be reused across multiple meets.

## Citations for batch drafts

Set `source_url` in the JSON config (or pass `--source-url`) for a public
competition-wide results URL. Add event-specific links under `event_sources`,
using the short event title from the generated page names:

```json
{"event_sources": {"100 metri stile libero maschili": [{"url": "https://example.org/final.pdf", "title": "Risultati finale"}]}}
```

Each citation requires `url` and `title`. URLs must be absolute HTTP(S) links;
malformed citations fail before any output is written. A source filed under a
title absent from the meet produces a warning in `review_report.json`.
The generated index highlights pages missing sources, and the manifest includes
each page's `source_count`. Configured links still need editorial verification:
these checks do not contact websites or confirm that a URL supports a result.

## Qualification review

The batch review report includes `qualification_review`: Q-marked swims whose
next-round entry has no result, or whose next-round result is `DNS`, `WDR` or
`SICK`. Each case identifies the swimmer or relay team, the source round and
the next round. The index shows the number of cases to check against official
qualification/withdrawal lists. These are review prompts, not confirmed
withdrawals; qualification marks still describe presence in next-round entries
or results. An absent next-round entry alone does not establish a withdrawal.

## Result completeness

Batch export checks every `RESULT` element in the meet against the records it
actually reads. Results in an unsupported XML location cause an error before
any output is written, including with `--overwrite`. The error gives the number
of unhandled records and up to five affected event IDs. The review report's
`source_result_count` records the XML total alongside the parsed and exported
result totals; status rows and relay results are included in these counts.

## Configuration checks

Unknown JSON config fields are rejected so a misspelling cannot silently drop
an option. Article metadata (`competition_title`, `navigation_template`, `city`,
`venue`) must use plain-text strings. Empty optional metadata strings are allowed.
Nation overrides use uppercase three-letter codes and nonempty wikitext strings,
for example `"nations": {"ITA": "{{ITA|nuoto}}"}`. Invalid configuration reports
the affected field before any draft pages are written.

## Local wikitext previews

Open the exported `index.html` and choose an event to read its complete wikitext
in a browser. Select the text inside the read-only box with Ctrl+A or Cmd+A,
then copy it into Wikipedia's source editor. Each preview also links to the
downloadable `.wiki` file and review report; the manifest records its
`preview_filename`. Previews work offline and display escaped source text.
Use Wikipedia's own preview to check rendered tables and templates before
publishing; the local preview does not render MediaWiki syntax or publish pages.

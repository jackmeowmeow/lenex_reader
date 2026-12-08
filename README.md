# lenex_reader

Convert LENEX XML swimming results, including Omega Timing exports, into Italian
Wikipedia wikitext: a complete set of event-page drafts in one run, or individual
result tables through the original interactive scripts.
The project grew out of editing swimming-event pages: generating the result
tables manually takes time, so this script provides a starting point for them.

## Export every event page in one run

Only Python's standard library is needed:

```sh
python3 export_wikipedia.py RESULTS_IN_XML_FORMAT.xml --output wiki_pages --config examples/beijing_2026.json
```

The same arguments work with `python3 main2_0.py`. This exports one `.wiki` file
per medal event, grouping its heats, semifinals, swim-offs and final. Relays
include line-ups, with preliminary-only swimmers marked in the podium. Slow and
fast series of timed finals share one overall results table.

The folder also contains `index.html`, `manifest.json`, `review_report.json` and
`athlete_names.json`. The manifest maps every file to its Wikipedia page title;
the report lists result totals, inferred places, heat-reference conflicts and
pages missing source URLs. Nothing is published automatically. A nonempty output
folder is protected unless you explicitly pass `--overwrite`.

For other competitions, supply `--competition-title "Italian competition title"`
or use a JSON config. The Beijing example supplies Italian location/navigation
metadata and official result links copied from existing event articles on
Italian Wikipedia; these links still need checking against the intended round.
It contains links for ten events, with the remaining source gaps reported.
It does not contain the input XML or swimmers' dates of birth.

Supported config keys:

- `competition_title`, `navigation_template`, `city`, `venue`: article metadata.
- `athletes`: athlete ID to Wikipedia title, or an object with `page` and `label`.
  For example: `"123": {"page": "Name (nuotatore)", "label": "Name"}`.
- `nations`: country code to wikitext, for reviewed national/neutral-team templates.
- `source_url`: public official results URL added to all pages; also available
  as `--source-url`.
- `event_sources`: short event title to a list of objects with `url` and `title`,
  for example `"50 metri stile libero maschili": [{"url": "https://example.org/results.pdf", "title": "Risultati finale"}]`.

Batch export uses supplied `RESULT.place` or a single unambiguous standard
`RANKING` collection before falling back to numeric competition ranks. Fallbacks
are reported. Qualification marks follow the competitors in actual next-round
entries/results, including direct-to-final events, rather than a fixed 8/16
cut-off. Check withdrawals against official qualification lists. Standard
`HEAT.number` takes precedence over conflicting legacy `RESULT.heat` attributes;
all conflicts are listed for review.

Swimmer spellings, family-name order, Wikipedia disambiguation and nation
templates need review. Use `athlete_names.json` to prepare name overrides.
Record history and record flags absent from the XML are left for the editor;
the program does not derive world records from a meet's fastest times.

## Original interactive table export

Only Python's standard library is needed. From the repository directory:

```sh
python3 main2_0.py
```

Enter the path to your `.lef` or other **plain XML** LENEX file when prompted.
The script writes `swimming_results.txt` in the current directory, replacing
that file if it already exists. Copy the generated wikitext into Wikipedia's
source editor and review it before publishing.

`main2_0.py` includes round-specific tables, qualification highlighting and medal
templates. `main.py` retains the earlier basic table format. Both use the same
result reader and numeric time sorting.

For a reproducible demo, run either script and enter:

```text
tests/fixtures/results.lef
```

The fixture uses invented swimmers and times, not real meet results.

## Result handling

- Times are compared as integer hundredths, not formatted text. A time of
  `00:02:00.00` therefore sorts before `00:10:00.00`.
- The standard `HH:MM:SS.ss` format and legacy `MM:SS.ss` input are accepted.
- Missing times, `NT`, zero placeholders and malformed times are retained
  without a position. Malformed times produce a warning instead of discarding
  the rest of the file.
- `DSQ`, `DNS`, `DNF`, `SICK`, `WDR`, `EXH` and other non-empty status codes are
  shown in the notes column. These rows receive no position, medal or `Q`.
- Missing lane/heat fields do not cause a swimmer to disappear. Standard
  `heatid` references are resolved through the event's `HEATS` collection;
  legacy direct `heat` attributes remain supported.
- Equal valid times receive competition ranks, such as `1, 2, 2, 4`, while
  retaining source order within a tie. A tie across a qualification cut-off
  is left unmarked rather than decided by row order.

The parsing rules follow the
[LENEX 3.0 technical documentation](https://wiki.swimrankings.net/images/6/62/Lenex_3.0_Technical_Documentation.pdf).

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The regression suite covers time sorting, missing results, statuses, ties, table
columns, batch round grouping, source rankings, relay substitutions, actual
qualifiers, timed finals, configuration and output protection. It uses invented
swimmers and times.

## Limits

- Batch export handles a single meet with open-event classifications. Multiple
  age-group ranking collections, multi-meet aggregation and compressed LENEX
  archives are unsupported. Extract archives to plain XML first.
- Source event numbers or previous-event links must consistently identify each
  medal event. Conflicting styles, duplicate competitors and broken round links
  cause a clear error rather than silently mixing results.
- The original interactive scripts still handle individual results only and
  infer positions and qualification cut-offs. Use the batch command for relays,
  supplied places and actual next-round qualification marks.
- `lenex_results.py` and `wikitext.py` support the original table workflow;
  `wikipedia_export.py` handles complete page drafts and `export_wikipedia.py`
  provides its command-line interface.

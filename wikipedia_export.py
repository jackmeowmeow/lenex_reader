"""Build Italian Wikipedia event-page drafts from a complete, single-meet LENEX."""

import hashlib
import html
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlsplit

from lenex_results import format_swim_time, parse_swim_time


STROKES = {"FREE": "stile libero", "BACK": "dorso", "BREAST": "rana",
           "FLY": "farfalla", "MEDLEY": "misti"}
ROUNDS = {"PRE": "Batterie", "SOP": "Spareggio batterie", "SEM": "Semifinali",
          "SOS": "Spareggio semifinali", "FIN": "Finale", "TIM": "Serie lente",
          "FHT": "Serie veloce"}
PHASE_ORDER = {"PRE": 0, "SOP": 1, "SEM": 2, "SOS": 3, "FIN": 4}
FINAL_ROUNDS = {"FIN", "TIM", "FHT"}
MEDALS = {1: "O", 2: "A", 3: "B"}


def text(value):
    """Escape XML strings used as text inside generated wikitext."""
    value = html.escape(str(value), quote=False)
    for character, entity in (("|", "&#124;"), ("[", "&#91;"), ("]", "&#93;"),
                              ("{", "&#123;"), ("}", "&#125;")):
        value = value.replace(character, entity)
    return " ".join(value.split())


def positive_int(value):
    return int(value) if value and re.fullmatch(r"[0-9]+", value) and int(value) > 0 else None


def phase(code):
    # Timed finals have one overall classification, including the slow series.
    return "FIN" if code in {"TIM", "FHT"} else code


def validate_athlete_mappings(config):
    """Reject malformed name overrides before reading or exporting the meet."""
    if not isinstance(config, dict):
        raise ValueError("Config must be a JSON object.")
    mappings = config.get("athletes", {})
    if not isinstance(mappings, dict):
        raise ValueError("Config athletes must be an object keyed by athlete ID.")
    for athlete_id, mapping in mappings.items():
        context = f"Config athletes[{athlete_id!r}]"
        if not isinstance(athlete_id, str) or not athlete_id.strip():
            raise ValueError("Config athletes keys must be nonempty athlete ID strings.")
        if isinstance(mapping, str):
            page = mapping
            if not page.strip():
                raise ValueError(f"{context} must be a nonempty page title.")
        elif isinstance(mapping, dict):
            unknown = mapping.keys() - {"page", "label"}
            if unknown:
                raise ValueError(f"{context} has unknown fields: {', '.join(sorted(unknown))}.")
            for key, value in mapping.items():
                if not isinstance(value, str):
                    raise ValueError(f"{context}.{key} must be a string.")
                if not value.strip() and (key == "label" or value != ""):
                    raise ValueError(f"{context}.{key} must not be blank.")
            page = mapping.get("page", mapping.get("label", ""))
        else:
            raise ValueError(f"{context} must be a page-title string or an object with page/label fields.")
        if any(c in page for c in "|[]{}<>\n\r\t"):
            raise ValueError(f"{context} must use a plain page title, without wikitext or control characters.")


def validate_source_url(url, context):
    if not isinstance(url, str) or not url:
        raise ValueError(f"{context}: Invalid source URL; expected a nonempty HTTP(S) URL.")
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        # Accessing port also detects invalid/non-numeric port specifications.
        parsed.port
    except ValueError:
        valid = False
    if not valid or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "|{}[]<>" for c in url):
        raise ValueError(f"{context}: Invalid source URL: {url!r}")


def validate_article_config(config):
    allowed = {"competition_title", "navigation_template", "city", "venue",
               "athletes", "nations", "source_url", "event_sources"}
    unknown = config.keys() - allowed
    if unknown:
        raise ValueError("Unknown config fields: " + ", ".join(sorted(unknown)) + ".")
    for key in ("competition_title", "navigation_template", "city", "venue"):
        if key not in config:
            continue
        value = config[key]
        if not isinstance(value, str):
            raise ValueError(f"Config {key} must be a string.")
        if value and not value.strip():
            raise ValueError(f"Config {key} must not contain only whitespace.")
        if any(c in value for c in "|[]{}<>\n\r\t"):
            raise ValueError(f"Config {key} must be a plain title, without wikitext or control characters.")
    nations = config.get("nations", {})
    if not isinstance(nations, dict):
        raise ValueError("Config nations must be an object keyed by three-letter nation code.")
    for code, markup in nations.items():
        if not isinstance(code, str) or not re.fullmatch("[A-Z]{3}", code):
            raise ValueError(f"Config nations key {code!r} must be a three-letter uppercase code.")
        if not isinstance(markup, str) or not markup.strip():
            raise ValueError(f"Config nations[{code!r}] must be a nonempty wikitext string.")


def validate_citations(config):
    """Check every configured citation, including ones for unused event titles."""
    if "source_url" in config:
        validate_source_url(config["source_url"], "Config source_url")
    sources = config.get("event_sources", {})
    if not isinstance(sources, dict):
        raise ValueError("Config event_sources must be an object keyed by short event title.")
    for title, citations in sources.items():
        context = f"Config event_sources[{title!r}]"
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Config event_sources keys must be nonempty short event titles.")
        if not isinstance(citations, list):
            raise ValueError(f"{context} must be a list of citation objects.")
        for index, citation in enumerate(citations):
            location = f"{context}[{index}]"
            if not isinstance(citation, dict):
                raise ValueError(f"{location} must be an object with url and title fields.")
            if citation.keys() - {"url", "title"}:
                raise ValueError(f"{location} supports only url and title fields.")
            validate_source_url(citation.get("url"), location + ".url")
            if not isinstance(citation.get("title"), str) or not citation["title"].strip():
                raise ValueError(f"{location}.title must be a nonempty string.")


@dataclass
class Result:
    event_id: str
    identity: str
    nation: str
    athlete_id: str = ""
    members: list = field(default_factory=list)
    status: str = ""
    raw_time: str = ""
    hundredths: object = None
    place: object = None
    place_source: str = ""
    medal: str = ""
    lane: str = ""
    heat: str = ""
    final_letter: str = ""
    comment: str = ""

    @property
    def rankable(self):
        return not self.status and self.hundredths is not None


@dataclass
class Event:
    id: str
    number: str
    previous: str
    gender: str
    distance: int
    stroke: str
    relay_count: int
    date: str
    daytime: str
    code: str
    results: list = field(default_factory=list)
    participants: set = field(default_factory=set)

    @property
    def signature(self):
        return self.gender, self.distance, self.stroke, self.relay_count


class Meet:
    def __init__(self, path, config=None):
        self.path = Path(path)
        self.config = {} if config is None else config
        validate_athlete_mappings(self.config)
        validate_article_config(self.config)
        validate_citations(self.config)
        self.warnings = []
        self.heat_conflicts = []
        self.athletes = {}
        self.events = {}
        self.groups = {}
        self.source_bytes = self.path.read_bytes()
        root = ET.fromstring(self.source_bytes)
        # Namespace prefixes do not change the meaning of LENEX elements.
        for element in root.iter():
            element.tag = element.tag.rsplit("}", 1)[-1]
        meets = root.findall("./MEETS/MEET")
        if len(meets) != 1:
            raise ValueError("Export requires exactly one MEET in the LENEX file.")
        meet = meets[0]
        source_results = set(meet.findall(".//RESULT"))
        self.source_result_count = len(source_results)
        parsed_results = set()
        self.metadata = dict(meet.attrib)
        heat_map = {}
        ranking_maps = {}
        for session in meet.findall("./SESSIONS/SESSION"):
            day = session.get("date", "")
            if day:
                date.fromisoformat(day)
            for element in session.findall("./EVENTS/EVENT"):
                event_id = element.get("eventid", "")
                if not event_id or event_id in self.events:
                    raise ValueError(f"Missing or duplicate event ID: {event_id!r}")
                style = element.find("SWIMSTYLE")
                if style is None:
                    raise ValueError(f"Event {event_id} has no SWIMSTYLE.")
                gender = element.get("gender", "")
                stroke = style.get("stroke", "")
                if gender not in {"M", "F", "X"} or stroke not in STROKES:
                    raise ValueError(f"Unsupported swimming event: {event_id}, {gender}, {stroke}")
                heats = element.findall("./HEATS/HEAT")
                for heat in heats:
                    heat_id = heat.get("heatid", "")
                    if heat_id in heat_map:
                        raise ValueError(f"Duplicate heat ID {heat_id!r}")
                    heat_map[heat_id] = dict(heat.attrib)
                times = sorted(h.get("daytime", "") for h in heats if h.get("daytime"))
                event = Event(
                    event_id, element.get("number", ""), element.get("preveventid", ""),
                    gender, int(style.get("distance", "0")), stroke,
                    int(style.get("relaycount", "1")), day,
                    times[0] if times else element.get("daytime", ""),
                    element.get("round", ""),
                )
                if event.code not in ROUNDS:
                    raise ValueError(f"Unsupported round {event.code!r} in event {event_id}.")
                if event.distance <= 0 or event.relay_count <= 0:
                    raise ValueError(f"Invalid distance/relay count in event {event_id}.")
                self.events[event_id] = event
                rankings = element.findall("./AGEGROUPS/AGEGROUP/RANKINGS")
                if len(rankings) > 1:
                    raise ValueError(f"Event {event_id} has multiple age-group classifications; "
                                     "a single open-event page would be ambiguous.")
                ranking_maps[event_id] = {
                    r.get("resultid"): (r.get("place", ""), r.get("medal", ""))
                    for collection in rankings for r in collection.findall("RANKING")
                    if r.get("resultid")
                }

        clubs = meet.findall("./CLUBS/CLUB")
        for club in clubs:
            for athlete in club.findall("./ATHLETES/ATHLETE"):
                athlete_id = athlete.get("athleteid", "")
                if not athlete_id or athlete_id in self.athletes:
                    raise ValueError(f"Missing or duplicate athlete ID: {athlete_id!r}")
                last = athlete.get("lastname", "")
                # Retain mixed-case spellings such as McEvoy; case conversion
                # for all-capitals source surnames can be overridden by ID.
                last = last.title() if last.isupper() else last
                self.athletes[athlete_id] = {
                    "source_name": " ".join(filter(None, (athlete.get("firstname", ""), last))),
                    "firstname": athlete.get("firstname", ""),
                    "lastname": athlete.get("lastname", ""),
                    "nation": club.get("nation", ""),
                }

        def add_entries(entity, identity):
            for entry in entity.findall("./ENTRIES/ENTRY"):
                event = self.events.get(entry.get("eventid", ""))
                if event:
                    event.participants.add(identity)

        def add_result(element, identity, nation, athlete_id="", members=None):
            event_id = element.get("eventid", "")
            if event_id not in self.events:
                raise ValueError(f"Result references unknown event {event_id!r}.")
            event = self.events[event_id]
            raw = element.get("swimtime", "").strip()
            status = element.get("status", "").strip().upper()
            numeric = parse_swim_time(raw)
            ranking = ranking_maps[event_id].get(element.get("resultid"))
            rank_text, medal = ranking if ranking else (element.get("place", ""), "")
            position = positive_int(rank_text) if not status and numeric is not None else None
            source = ("RANKING" if ranking else "RESULT.place") if position else ""
            reference = heat_map.get(element.get("heatid", ""), {})
            legacy_heat = element.get("heat", "")
            heat = reference.get("number", "") or legacy_heat
            if reference.get("number") and legacy_heat and heat != legacy_heat:
                self.heat_conflicts.append({"event_id": event_id, "identity": identity,
                                            "heat": legacy_heat, "resolved_heat": heat})
            result = Result(event_id, identity, nation, athlete_id, members or [], status,
                            raw, numeric, position, source, medal, element.get("lane", ""),
                            heat, reference.get("final", ""), element.get("comment", ""))
            event.results.append(result)
            parsed_results.add(element)
            event.participants.add(identity)
            if numeric is None and raw not in {"", "NT", "00:00:00.00"}:
                self.warnings.append(f"Event {event_id}: malformed time {raw!r} for {identity}.")

        for club_index, club in enumerate(clubs):
            nation = club.get("nation", "")
            for athlete in club.findall("./ATHLETES/ATHLETE"):
                athlete_id = athlete.get("athleteid")
                identity = "athlete:" + athlete_id
                add_entries(athlete, identity)
                for result in athlete.findall("./RESULTS/RESULT"):
                    if self.events.get(result.get("eventid")) and self.events[result.get("eventid")].relay_count != 1:
                        raise ValueError("Individual result references a relay event.")
                    add_result(result, identity, nation, athlete_id)
            for relay in club.findall("./RELAYS/RELAY"):
                identity = f'relay:{club_index}:{relay.get("number", "1")}:{relay.get("gender", "")}'
                add_entries(relay, identity)
                for result in relay.findall("./RESULTS/RESULT"):
                    members = []
                    positions = result.findall("./RELAYPOSITIONS/RELAYPOSITION")
                    for leg in sorted(positions, key=lambda p: positive_int(p.get("number")) or 999):
                        athlete_id = leg.get("athleteid", "")
                        members.append(athlete_id)
                        if athlete_id not in self.athletes:
                            self.warnings.append(f"Unknown relay athlete {athlete_id} in event "
                                                 f'{result.get("eventid", "")} .')
                    event = self.events.get(result.get("eventid"))
                    if event and event.relay_count == 1:
                        raise ValueError("Relay result references an individual event.")
                    add_result(result, identity, nation, members=members)

        unhandled = source_results - parsed_results
        if unhandled:
            event_ids = sorted({element.get("eventid", "(missing)") for element in unhandled})
            raise ValueError(f"Unsupported result location: {len(unhandled)} of "
                             f"{self.source_result_count} RESULT records could not be read "
                             f"(event IDs: {', '.join(event_ids[:5])}). "
                             "Expected athlete or relay RESULTS under CLUBS/CLUB. No pages were written.")

        for event in self.events.values():
            seen = set()
            for result in event.results:
                if result.identity in seen:
                    raise ValueError(f"Duplicate competitor in event {event.id}: {result.identity}")
                seen.add(result.identity)
            if event.previous and event.previous != "-1":
                previous = self.events.get(event.previous)
                if previous is None or previous.signature != event.signature:
                    raise ValueError(f"Invalid previous-event link for event {event.id}.")
            # Detect loops even when source event numbers are available.
            root_id, visited = event.id, set()
            while root_id in self.events:
                if root_id in visited:
                    raise ValueError(f"Cyclic previous-event links at {event.id}.")
                visited.add(root_id)
                previous = self.events[root_id].previous
                if not previous or previous == "-1":
                    break
                root_id = previous
            key = "number:" + event.number if event.number else "root:" + root_id
            group = self.groups.setdefault(key, [])
            if group and group[0].signature != event.signature:
                raise ValueError(f"Inconsistent styles sharing event number {event.number}.")
            group.append(event)
        if not self.groups:
            raise ValueError("The meet contains no supported swimming events.")
        for athlete_id in sorted(self.config.get("athletes", {}).keys() - self.athletes.keys()):
            self.warnings.append(f"Configured athlete ID {athlete_id!r} is absent from this meet; mapping unused.")
        event_titles = {self.title(group) for group in self.groups.values()}
        for title in sorted(self.config.get("event_sources", {}).keys() - event_titles):
            self.warnings.append(f"Configured source event title {title!r} is absent from this meet; citations unused.")

    def sources_for(self, short_title):
        sources = list(self.config.get("event_sources", {}).get(short_title, []))
        if self.config.get("source_url"):
            sources.append({"url": self.config["source_url"], "title": "Risultati ufficiali della competizione"})
        return sources

    def athlete_link(self, athlete_id):
        athlete = self.athletes.get(athlete_id, {})
        fallback = athlete.get("source_name", f"Atleta {athlete_id}")
        mapped = self.config.get("athletes", {}).get(athlete_id, fallback)
        if isinstance(mapped, str):
            label = page = mapped
        else:
            label = mapped.get("label", fallback)
            page = mapped.get("page", label)
        if not page:
            return text(label)
        return "[[" + text(page) + ("|" + text(label) if label != page else "") + "]]"

    def nation(self, code):
        override = self.config.get("nations", {}).get(code)
        if override is not None:
            return override
        if code == "NAB":
            return "[[Atleti neutrali autorizzati|NAB]]"
        return "{{" + code + "}}" if re.fullmatch("[A-Z]{3}", code) else text(code) or "—"

    def title(self, group):
        e = group[0]
        stroke = STROKES[e.stroke]
        if e.relay_count > 1:
            gender = {"M": "maschile", "F": "femminile", "X": "mista"}[e.gender]
            return f"Staffetta {e.relay_count}x{e.distance} metri {stroke} {gender}"
        gender = {"M": "maschili", "F": "femminili", "X": "misti"}[e.gender]
        return f"{e.distance} metri {stroke} {gender}"

    def sorted_results(self, events):
        results = [r for event in events for r in event.results]
        official = any(r.place is not None for r in results)
        if not official:
            timed = sorted((r for r in results if r.rankable), key=lambda r: r.hundredths)
            previous_time, place = None, None
            for index, result in enumerate(timed, 1):
                if previous_time != result.hundredths:
                    place = index
                result.place, result.place_source = place, "inferred from time"
                previous_time = result.hundredths
            if timed:
                warning = "Inferred ranking from times for events " + ", ".join(e.id for e in events) + "."
                if warning not in self.warnings:
                    self.warnings.append(warning)
        return sorted(results, key=lambda r: (
            0 if r.place is not None else 1,
            r.place if r.place is not None else 999999,
            r.hundredths if r.rankable else 999999999,
        ))

    def qualifier_ids(self, group, current_phase):
        target = "SEM" if current_phase in {"PRE", "SOP"} and any(e.code == "SEM" for e in group) else "FIN"
        if current_phase not in {"PRE", "SOP", "SEM", "SOS"}:
            return set()
        return set().union(*(e.participants for e in group if e.code == target))

    def qualification_review(self, group):
        """List Q-marked swims whose next-round participation needs checking."""
        cases = []
        for event in group:
            if event.code not in {"PRE", "SOP", "SEM", "SOS"}:
                continue
            target = "SEM" if event.code in {"PRE", "SOP"} and any(e.code == "SEM" for e in group) else "FIN"
            for result in event.results:
                if not result.rankable:
                    continue
                for next_event in group:
                    if next_event.code != target or result.identity not in next_event.participants:
                        continue
                    next_result = next((r for r in next_event.results if r.identity == result.identity), None)
                    status = next_result.status if next_result else ""
                    if next_result is not None and status not in {"DNS", "WDR", "SICK"}:
                        continue
                    cases.append({"event_title": self.title(group), "from_event_id": event.id,
                                  "next_event_id": next_event.id, "identity": result.identity,
                                  "athlete_id": result.athlete_id, "next_round_status": status,
                                  "reason": "entry_without_result" if next_result is None else "next_round_non_start"})
        return cases

    def entrant(self, result, relay=False, podium=False, group=None):
        if not relay:
            return self.athlete_link(result.athlete_id)
        final_ids = list(result.members)
        heat_only = []
        if podium:
            for event in group or []:
                if event.code not in {"PRE", "SEM"}:
                    continue
                for earlier in event.results:
                    if earlier.identity == result.identity and earlier.rankable:
                        for member in earlier.members:
                            if member not in final_ids and member not in heat_only:
                                heat_only.append(member)
        links = [self.athlete_link(member) for member in final_ids]
        links += ["''" + self.athlete_link(member) + "*''" for member in heat_only]
        return self.nation(result.nation) + ("<br /><small>" + "<br />".join(links) + "</small>" if links else "")

    def table(self, group, events, current_phase):
        relay = group[0].relay_count > 1
        results = self.sorted_results(events)
        show_heat = current_phase != "FIN" or any(e.code in {"TIM", "FHT"} for e in events)
        header = ["Pos."] + (["Batteria"] if show_heat else []) + ["Corsia"]
        header += ["Squadra e frazionisti"] if relay else ["Atleta", "Nazionalità"]
        header += ["Tempo", "Note"]
        lines = ['{| class="wikitable sortable" style="text-align:center"', "|-", "! " + " !! ".join(header)]
        qualified_ids = self.qualifier_ids(group, current_phase)
        if not results:
            return "<!-- Nessun risultato presente nel file per questo turno. -->"
        for r in results:
            eligible_medal = current_phase == "FIN" and r.rankable and r.final_letter in {"", "A"}
            medal = MEDALS.get(r.place) if eligible_medal else None
            if r.medal == "NONE":
                medal = None
            elif eligible_medal and r.medal in {"GOLD", "SILVER", "BRONZE"}:
                medal = {"GOLD": "O", "SILVER": "A", "BRONZE": "B"}[r.medal]
            qualified = r.rankable and r.identity in qualified_ids
            lines.append("|-{{Sfondo|" + medal + "}}" if medal else "|-{{sfondo|Q}}" if qualified else "|-")
            position = text(r.status) or (str(r.place) if r.place is not None else "—")
            if medal:
                position = f"data-sort-value={r.place} | " + "{{Med|" + medal + "|Podio}}"
            cells = [position] + ([text(r.heat)] if show_heat else []) + [text(r.lane)]
            cells.append("align=left|" + self.entrant(r, relay))
            if not relay:
                cells.append("align=left|" + self.nation(r.nation))
            display = format_swim_time(r.hundredths, wiki=True) if r.hundredths is not None else r.raw_time or "NT"
            notes = [text(r.status)] if r.status else ["Q"] if qualified else []
            if r.comment:
                notes.append(text(r.comment))
            cells += [text(display), "; ".join(notes)]
            lines.append("| " + " || ".join(cells))
        return "\n".join(lines + ["|}"])

    def render(self, group, competition):
        short_title = self.title(group)
        relay = group[0].relay_count > 1
        lines = ["{{torna a|" + competition + "}}"]
        if self.config.get("navigation_template"):
            lines.append("{{" + self.config["navigation_template"] + "}}")
        subject = "La gara della" if relay else "La gara dei"
        dates = sorted({e.date for e in group if e.date})
        date_templates = ["{{data|" + str(date.fromisoformat(day).day) + "|"
                          + str(date.fromisoformat(day).month) + "|"
                          + str(date.fromisoformat(day).year) + "}}" for day in dates]
        when = " il " + date_templates[0] if len(dates) == 1 else " nei giorni " + ", ".join(date_templates) if dates else ""
        location = self.config.get("city", self.metadata.get("city", ""))
        venue = self.config.get("venue", "")
        where = " presso [[" + text(venue) + "]]" if venue else ""
        if location:
            where += " a [[" + text(location) + "]]"
        lines += [f"{subject} '''{text(short_title.lower() if relay else short_title)}''' dei "
                  f"'''{text(competition.lower())}''' si è svolta{when}{where}.", ""]
        finals = [e for e in group if e.code in FINAL_ROUNDS]
        podium = [r for r in self.sorted_results(finals) if r.rankable and r.place in MEDALS
                  and r.final_letter in {"", "A"} and r.medal != "NONE"] if finals else []
        if podium:
            lines += ["== Podio ==", '{| class="wikitable"', "! Pos. !! "
                      + ("Squadra e frazionisti" if relay else "Atleta !! Nazione")]
            for r in podium:
                medal = MEDALS[r.place]
                cells = ["{{Med|" + medal + "|Mondo}}", self.entrant(r, relay, True, group)]
                if not relay:
                    cells.append(self.nation(r.nation))
                lines += ["|-{{Sfondo|" + medal + "}}", "| " + " || ".join(cells)]
            lines += ["|}", ""]
            if relay:
                lines += ["<small>* indica i nuotatori che hanno gareggiato solamente nei turni precedenti la finale.</small>", ""]
        lines += ["<!-- Record e relative annotazioni: integrare da fonti ufficiali; non sono inventati dal programma. -->",
                  "", "== Programma ==", '{| class="wikitable"', "! Data !! Ora !! Turno"]
        for event in sorted(group, key=lambda e: (e.date, e.daytime, e.id)):
            d = date.fromisoformat(event.date) if event.date else None
            day = f"{{{{data|{d.day}|{d.month}|{d.year}}}}}" if d else "—"
            lines += ["|-", f"| {day} || {text(event.daytime) or '—'} || {ROUNDS[event.code]}"]
        lines += ["|}", "", "== Risultati =="]
        phases = defaultdict(list)
        for event in group:
            phases[phase(event.code)].append(event)
        for current_phase in sorted(phases, key=lambda p: PHASE_ORDER.get(p, 99)):
            lines += ["=== " + ROUNDS[current_phase] + " ===", self.table(group, phases[current_phase], current_phase), ""]
        if any(e.code in {"PRE", "SEM", "SOP", "SOS"} for e in group):
            lines += ["<small>Q indica la presenza dell'atleta o della squadra negli elenchi del turno successivo contenuti nel file dei risultati.</small>", ""]
        sources = self.sources_for(short_title)
        lines += ["== Collegamenti esterni =="]
        if sources:
            for source in sources:
                url = source["url"]
                lines.append("* {{cita web|url=" + url + "|titolo=" + text(source["title"]) + "|lingua=en}}")
        else:
            lines.append("<!-- Aggiungere qui l'URL pubblico dei risultati ufficiali usati come fonte. -->")
        lines += ["", "{{Portale|nuoto}}", "", "[[Categoria:" + competition + "|" + text(short_title) + "]]", ""]
        return "\n".join(lines)


def source_preview(title, filename, content):
    """An offline, escaped source view; Wikipedia templates are not rendered."""
    return ("<!doctype html><html lang='it'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>" + html.escape(title) + "</title>"
            "<style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 20px}"
            "textarea{box-sizing:border-box;width:100%;height:65vh;font:14px/1.5 monospace}"
            "h1{font-size:1.5rem}a{color:#174b9c}</style></head><body>"
            "<p><a href='index.html'>Tutte le bozze</a> · <a href='" + html.escape(filename, quote=True)
            + "' download>Scarica il file .wiki</a> · <a href='review_report.json'>Rapporto di verifica</a></p>"
            "<h1>" + html.escape(title) + "</h1>"
            "<p>Anteprima del wikitesto. Per vedere tabelle e template, usa l'anteprima di Wikipedia. "
            "La bozza non è stata pubblicata.</p>"
            "<p>Seleziona il testo nel riquadro (Ctrl+A o Cmd+A) e copialo nell'editor sorgente di Wikipedia.</p>"
            "<label for='wikitext'>Wikitesto completo</label>"
            "<textarea id='wikitext' readonly spellcheck='false' wrap='off'>"
            + html.escape(content) + "</textarea></body></html>")


def export_pages(input_path, output_dir, config=None, overwrite=False):
    """Validate and render all events before writing the output folder."""
    meet = Meet(input_path, config)
    config = meet.config
    competition = config.get("competition_title", "")
    if not competition:
        years = {e.date[:4] for e in meet.events.values() if e.date}
        if len(years) == 1 and meet.metadata.get("course") == "SCM" and "World Aquatics" in meet.metadata.get("name", ""):
            competition = "Campionati mondiali di nuoto in vasca corta " + next(iter(years))
            config.setdefault("navigation_template", "NuotoMondialiVascaCorta" + next(iter(years)))
        else:
            raise ValueError("Supply competition_title in a config or --competition-title.")
    for key in ("competition_title", "navigation_template"):
        value = config.get(key, competition if key == "competition_title" else "")
        if any(c in value for c in "|[]{}\n\r"):
            raise ValueError(f"Invalid {key}.")
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()) and not overwrite:
        raise ValueError("Output folder is not empty. Choose a new folder or pass --overwrite.")
    ordered = sorted(meet.groups.values(), key=lambda g: (positive_int(g[0].number) or 999999, meet.title(g)))
    manifest, generated, titles = [], {}, set()
    for index, group in enumerate(ordered, 1):
        short = meet.title(group)
        title = competition + " - " + short
        if title in titles:
            raise ValueError("Two event groups would generate the same page: " + title)
        titles.add(title)
        filename = f"{index:02d}_" + re.sub(r"[^\w.-]+", "_", short, flags=re.UNICODE) + ".wiki"
        content = meet.render(group, competition)
        generated[filename] = content
        preview_filename = filename.removesuffix(".wiki") + ".html"
        generated[preview_filename] = source_preview(title, filename, content)
        manifest.append({"title": title, "filename": filename, "preview_filename": preview_filename,
                         "event_ids": [e.id for e in group],
                         "result_count": sum(len(e.results) for e in group),
                         "source_count": len(meet.sources_for(short)),
                         "relay": group[0].relay_count > 1,
                         "wikipedia_url": "https://it.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))})
    results = [r for e in meet.events.values() for r in e.results]
    report = {
        "source_file": meet.path.name,
        "source_sha256": hashlib.sha256(meet.source_bytes).hexdigest(),
        "competition_title": competition,
        "page_count": len(manifest), "round_count": len(meet.events),
        "individual_page_count": sum(not p["relay"] for p in manifest),
        "relay_page_count": sum(p["relay"] for p in manifest),
        "result_count": len(results), "exported_result_count": sum(p["result_count"] for p in manifest),
        "source_result_count": meet.source_result_count,
        "relay_result_count": sum(bool(r.members) or r.identity.startswith("relay:") for r in results),
        "status_counts": dict(Counter(r.status for r in results if r.status)),
        "ranking_sources": dict(Counter(r.place_source or "unranked" for r in results)),
        "athlete_count": len(meet.athletes),
        "mapped_athlete_count": sum(a in config.get("athletes", {}) for a in meet.athletes),
        "pages_without_configured_sources": [p["title"] for p in manifest if not p["source_count"]],
        "qualification_review": [case for group in ordered for case in meet.qualification_review(group)],
        "heat_reference_conflicts": meet.heat_conflicts,
        "warnings": meet.warnings,
        "review_notes": [
            "Drafts only: no Wikipedia edits or uploads have been performed.",
            "Records/history/record flags are not invented when absent from the source XML.",
            "Q is based on actual next-round entries/results, not a fixed cut-off or a source qualification flag. Withdrawn qualifiers need editorial review.",
            "Check unmapped athlete spellings, family-name order, Wikipedia disambiguation and nation templates before publishing.",
            "Official RESULT.place or one unambiguous RANKING collection is used where available; inferred places are reported.",
            "Standard HEAT.number takes precedence over a conflicting legacy RESULT.heat; conflicts are listed.",
            "An XML input is not a public citation: add official result URLs where no sources have been configured.",
        ],
    }
    # Render and validate all content before writing any output files.
    output.mkdir(parents=True, exist_ok=True)
    for filename, content in generated.items():
        (output / filename).write_text(content, encoding="utf-8")
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "review_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    names = {key: {"source_name": value["source_name"],
                   "configured": config.get("athletes", {}).get(key),
                   "nation": value["nation"]} for key, value in meet.athletes.items()}
    (output / "athlete_names.json").write_text(json.dumps(names, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    links = "\n".join("<li><a href='" + html.escape(p["preview_filename"], quote=True) + "'>"
                      + html.escape(p["title"]) + "</a> · <a href='" + html.escape(p["filename"], quote=True)
                      + "' download>.wiki</a> — " + str(p["result_count"]) + " risultati · "
                      + ("Fonti da verificare: " + str(p["source_count"]) if p["source_count"]
                         else "<strong>Fonte da aggiungere</strong>") + "</li>" for p in manifest)
    summary = ("<!doctype html><html lang='it'><meta charset='utf-8'><title>Bozze Wikipedia</title>"
               "<style>body{font:16px/1.6 system-ui;max-width:1100px;margin:40px auto;padding:0 24px}a{color:#174b9c}</style>"
               "<h1>" + html.escape(competition) + "</h1><p>" + str(len(manifest))
               + " bozze di gara. Aprire una bozza per leggere e copiare il wikitesto, oppure scaricare il file .wiki. "
               "Le pagine non sono state pubblicate.</p><p>Pagine senza fonti: " + str(len(report["pages_without_configured_sources"]))
               + ". I collegamenti configurati richiedono verifica editoriale.</p><p>"
               + "Passaggi di turno da verificare: " + str(len(report["qualification_review"])) + ".</p>"
               "<p><a href='review_report.json'>Rapporto di verifica</a> · "
               "<a href='athlete_names.json'>Nomi degli atleti da verificare</a></p><ol>" + links + "</ol></html>")
    (output / "index.html").write_text(summary, encoding="utf-8")
    return report, manifest

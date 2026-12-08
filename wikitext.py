"""Italian Wikipedia table formatting shared by the two command-line scripts."""


def _qualifiers(event, results):
    """Keep the existing round heuristic, but do not decide a cut-off tie."""
    round_name = event.get("event_round", "")
    if round_name == "PRE":
        limit = 16 if event.get("semis") == "yes" else 8
    elif round_name == "SEM":
        limit = 8
    else:
        return set()
    ranked = [r for r in results if r.get("position") is not None]
    # A tie spanning the last qualifying slot needs a sporting decision or
    # swim-off. Never assert Q for those swimmers based on source row order.
    cutoff_tie = None
    if len(ranked) > limit and ranked[limit - 1]["position"] == ranked[limit]["position"]:
        cutoff_tie = ranked[limit]["position"]
    return {r["position"] for r in ranked[:limit]
            if r["position"] != cutoff_tie}


def create_wikitables(result_data, event_data, enhanced=False):
    """Render positions/statuses without awarding places to non-finishers."""
    if not result_data or not event_data:
        return "No data found in the Lenex file.\n"

    content = []
    for number, (event, results) in enumerate(zip(event_data, result_data), 1):
        round_name = event.get("event_round", "")
        show_heat = not enhanced or round_name in ("PRE", "SEM")
        qualifiers = _qualifiers(event, results) if enhanced else set()
        headers = ["Posizione"]
        if show_heat:
            headers.append("Batteria")
        headers.extend(["Corsia", "Atleta", "Nazionalità", "Tempo", "Note"])
        content.extend([
            f'=== Event {number}: {event["event_name"]} ===\n',
            f'Event ID: {event["id_event"]}\n\n',
            '{| class="wikitable sortable" style="text-align:center"\n',
            "|-\n",
            "! " + " !! ".join(headers) + "\n",
        ])

        for result in results:
            position = result.get("position")
            qualified = position is not None and position in qualifiers
            medal = None
            if enhanced and round_name == "FIN":
                medal = {1: "O", 2: "A", 3: "B"}.get(position)
            if medal:
                content.append("|-{{Sfondo|" + medal + "}}\n")
                position_cell = (f"data-sort-value={position} | "
                                 + "{{Med|" + medal + "|Podio}}")
            else:
                content.append('|- bgcolor="bbf3bb"\n' if qualified else "|-\n")
                position_cell = str(position) if position is not None else "—"

            cells = [position_cell]
            if show_heat:
                cells.append(result["heat"])
            cells.extend([
                result["lane"],
                f'align=left|[[{result["name"]}]]',
                "align=left|{{" + result["nationality"] + "}}",
                result["time"],
                result.get("status", "") or ("Q" if qualified else ""),
            ])
            content.append("| " + " || ".join(cells) + "\n")
        content.append("|}\n\n")
    return "".join(content)

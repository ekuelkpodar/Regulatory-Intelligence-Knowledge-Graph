"""Link packet: for each change in a part, the rules that might explain it and what those rules say.

A reviewer deciding whether a final rule caused a change needs, side by side:
what the eCFR snapshots show changed, which rules are listed as possible causes
and why, each rule's own DATES statement, and its amendatory instructions for
the part. This module prints those, verbatim, and nothing else. It selects no
candidate, states no effective date and records nothing.

The packet quotes Federal Register and CFR text, so it is written under the
working directory and is not committed.
"""
from __future__ import annotations

from . import ids, reconcile
from .ingest import fr_text

HEADER = ("Every line here is unreviewed. A rule listed under a change is a possible cause found by matching dates and "
          "the eCFR's own pointers; it is not a finding that the rule made the change. Dates quoted from a rule are "
          "the rule's words. A later document may have corrected, delayed, stayed or withdrawn them.")


def _section_order(number: str) -> tuple:
    part, _, section = number.partition(".")
    digits = "".join(ch for ch in section if ch.isdigit())
    return (part, int(digits or 0), section)


def _quote(text: str) -> list:
    return ["> " + line if line.strip() else ">" for line in text.strip("\n").split("\n")]


def render(store, raw, documents, text_records, *, title, part, tolerance_days: int = reconcile.DEFAULT_TOLERANCE_DAYS) -> str:
    part_id = ids.cfr_part_id(title, part)
    held = {r["document_number"]: r for r in text_records if r.get("artifact_sha256")}
    proposals = reconcile.propose_links(store, documents, title=title, part=part, tolerance_days=tolerance_days)
    compared = {c["amendment_date"]: c for c in reconcile.compare_log_with_text(store, part_id)}
    lines = [f"# Link packet — {int(title)} CFR part {part}", "", HEADER, ""]
    for proposal in proposals:
        day = proposal["amendment_date"]
        lines += [f"## Change observed at {day}", ""]
        entry = compared.get(day, {})
        if entry.get("status") == "not_comparable":
            lines += [f"- Not comparable: {entry['reason']}.", ""]
        elif entry:
            lines += [f"- Sections added {entry['added']}, removed {entry['removed']}, changed {entry['changed']}; "
                      f"the change log and the text {'agree' if entry['status'] == 'agrees' else 'differ'}."]
            for key, label in (("in_log_with_only_a_pointer_change", "Only an amendment pointer changed on"),
                               ("in_log_with_only_a_note_change", "Only a source note changed on")):
                if entry.get(key):
                    lines.append(f"- {label}: " + ", ".join(f"`{p}`" for p in entry[key]) + ".")
            lines.append("")
        if proposal["outcome_any"] != "log_start":
            events = {e["id"]: e for e in reconcile.change_events(store, part_id)}
            lines += ["Change events in the source's log (the key is what `propose-link --change-event` takes): "
                      + "; ".join(f"`{events[i]['key']}` § {events[i]['identifier']}" + (" (removed)" if events[i]["removed"] else "")
                                  for i in proposal["change_event_ids"]) + ".", ""]
        lines += [f"Possible causes by effective date: {proposal['outcome_effective']}; "
                  f"by effective or publication date: {proposal['outcome_any']}.", ""]
        if not proposal["candidates"]:
            lines += ["No staged final rule matches this date.", ""]
        for candidate in proposal["candidates"]:
            number = candidate["document_number"]
            lines += [f"### {number} — {candidate.get('citation') or 'no citation staged'}", "",
                      f"- Listed because: {', '.join(candidate['basis'])}.",
                      f"- Published {candidate['publication_date']}; effective date in the API's metadata: "
                      f"{candidate['effective_on_as_published'] or 'none given'}."]
            if candidate.get("later_documents"):
                lines.append(f"- **Later documents on the same docket or RIN: {', '.join(candidate['later_documents'])}.** "
                             "Read them before relying on any date below.")
            record = held.get(number)
            if not record:
                lines += ["- The text of this document is not held. Fetch it before deciding.", ""]
                continue
            text, located = fr_text.text_of(raw, record), record["located"]
            action = fr_text.header(text)["action_as_printed"]
            lines += [f"- Text from {record['source_url']} (SHA-256 `{record['artifact_sha256'][:16]}…`).",
                      f"- The document's own ACTION line: {action or 'none found'}"
                      + ("" if action and "final rule" in action.lower() else
                         " **Not a final rule by its own description**, though it is staged as one."), ""]
            if located["dates_statement"]:
                span = located["dates_statement"]
                lines += ["The rule's DATES statement" + ("" if span["ends_at_next_label"] else " (its end was not found; cut at 4,000 characters)")
                          + f", characters {span['start']}–{span['end']}:", ""] + _quote(text[span["start"]:span["end"]]) + [""]
            else:
                lines += ["No DATES statement was found in this document.", ""]
            block = next((p for p in located["parts"] if p["part"] == str(part)), None)
            relevant = [i for i in located["instructions"]
                        if i["part"] == str(part) or str(part) in i["parts_named"]
                        or any(s.split(".")[0] == str(part) for s in i["sections_named"])]
            if not relevant:
                lines += [f"No amendatory instruction naming part {part} was found in this document.", ""]
            for instruction in relevant:
                label = (f"Instruction {instruction['number']}" if instruction["number"] is not None
                         else "Instruction printed without a number")
                lines += [f"{label}, characters {instruction['start']}–{instruction['end']}:", ""]
                lines += _quote(text[instruction["start"]:instruction["end"]]) + [""]
            if block and block["sections_printed"]:
                lines += [f"Section headings printed under part {part} in this document: "
                          + ", ".join(f"§ {s}" for s in sorted(block["sections_printed"], key=_section_order)) + ".", ""]
    lines += ["## Recording a decision", "",
              "A link is a person's claim, quoted from the rule. The character numbers above are what the commands take. "
              "Each command checks and shows the quote; add `--commit` to record a candidate under your name. Someone "
              "else then reviews it and an approver approves it (`review-packet`, `decide`).", "",
              "```sh",
              "python -m regkg --workdir <workdir> propose-link --document <number> --fr-text <fr-text file> \\",
              "    --provision <provision id> --start <n> --end <n> --change-event <chg_...> --resulting-version <version id> --actor <your name>",
              "python -m regkg --workdir <workdir> propose-date --document <number> --fr-text <fr-text file> \\",
              "    --kind effective --date <YYYY-MM-DD> --start <n> --end <n> --whole-document --actor <your name>",
              "python -m regkg --workdir <workdir> as-of <provision id> <date>     # shows the version ID observed on a date",
              "```", ""]
    return "\n".join(lines)

"""Shared Sentence Info formatting and user-editable debug report export."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile

from app.services.syntax_analysis import STRUCTURES


def labels_text(record):
    return "; ".join(STRUCTURES[key] for key in record.get("selected_labels", record.get("labels", [])))


def sentence_details(record):
    lines = [record["text"], "", "Structures: " + labels_text(record)]
    for hit in record["hits"]:
        heading = "Structure: " if hit.get("kind") in {"nominal_postmodifier", "comparison"} else "Verb chain: "
        lines.extend(["", heading + hit["text"], "Normalized: " + hit["normalized"],
                      "Labels: " + "; ".join(STRUCTURES[k] for k in hit["labels"])])
        if hit.get("kind") == "nominal_postmodifier":
            lines.extend(["Nominal: " + hit["nominal"], "Head noun: " + hit["noun"],
                          "Postposed modifier: " + hit["modifier"],
                          "Recognition: " + ("Supplementary rule (补充判断)" if hit["recognition"] == "supplementary"
                                             else "Dependency match (依存关系匹配)"),
                          "Reason: " + hit["reason"]])
        if hit.get("kind") == "comparison":
            lines.extend(["Variant: " + hit["variant"], "Markers: " + hit["markers"], "Reason: " + hit["reason"]])
        lines.extend(f"  {t['text']}: lemma={t['lemma']}; tag={t['tag']}; dep={t['dep']}; head={t['head']}"
                     for t in hit["evidence"])
    for clause in record["clauses"]:
        lines.extend(["", "Subject: " + ("; ".join(clause["subject"]) or "Not resolved"),
                      "Predicate: " + clause["predicate"],
                      "Object/complement: " + ("; ".join(clause["objects"]) or "None / not resolved")])
    lines.extend(["", "Structural matches are not a semantic subjunctive verdict.",
                  "Dependency analysis and supplementary rules can be incomplete or incorrect."])
    return "\n".join(lines)


def fenced(text, language="text"):
    # PDF text can itself contain Markdown fences. Preserve it verbatim without
    # letting it close the surrounding report section.
    length = max([3, *(len(m.group()) + 1 for m in re.finditer(r"`+", text))])
    fence = "`" * length
    return f"{fence}{language}\n{text}\n{fence}"


def debug_report(records, context):
    if not records:
        raise ValueError("Check at least one result to export.")
    metadata = dict(context, exported_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                    exported_items=len(records))
    sections = ["# Syntax Debug Info", "## General Info", fenced(json.dumps(metadata, ensure_ascii=False, indent=2), "json")]
    for number, record in enumerate(records, 1):
        row = record.get("debug_result_row", number)
        sections.extend([
            f"## Item {number} — Page {record['page_index'] + 1}, result row {row}",
            "### Sentence", fenced(record["text"]),
            "### Sentence Info", fenced(sentence_details(record)),
            "### 错误分析 / Error Analysis", "- 问题：\n- 预期结果：\n- 补充说明：",
        ])
    return "\n\n".join(sections) + "\n"


def write_debug_report(path, records, context):
    if Path(path).suffix.lower() != ".md":
        raise ValueError("Choose a Markdown (.md) file for the debug report.")
    content = debug_report(records, context).encode("utf-8")
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    if output.write(content) != len(content):
        error = output.errorString()
        output.cancelWriting()
        raise OSError(error)
    if not output.commit():
        raise OSError(output.errorString())

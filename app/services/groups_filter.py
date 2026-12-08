"""Pure snapshot matching and Markdown export. No PDF or UI objects retained."""
import re
from datetime import datetime
from pathlib import PureWindowsPath

from app.services.text_match import literal_match_spans, normalize_term_conditions


def compile_group_conditions(query):
    return [(condition, re.compile(condition.normalized_text(), 0 if condition.case_sensitive else re.IGNORECASE) if condition.regex else None)
            for condition in normalize_term_conditions(query.get("conditions", []))]


def group_matches(record, query, compiled):
    if query.get("scope") == "current_page" and record["page"] != query.get("page_index"):
        return False
    if not compiled:
        return True
    if not record.get("root_available", True):
        return False
    text = " ".join(record.get("root_text", "").split())
    hits = (pattern.search(text) is not None if condition.regex else
            next(literal_match_spans(text, condition.normalized_text(), whole_word=condition.whole_word,
                                    case_sensitive=condition.case_sensitive), None) is not None
            for condition, pattern in compiled)
    return any(hits) if query.get("mode") == "or" else all(hits)


def markdown_literal(text):
    """Preserve user text as prose, including explicit visual line breaks."""
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for line in text.split("\n"):
        line = line.replace("&", "&amp;")
        line = re.sub(r"([\\`*_{}\[\]<>#+.!|~=-])", r"\\\1", line)
        # Leading indentation must not turn a FreeText paragraph into a code block.
        if line.startswith((" ", "\t")):
            prefix = len(line) - len(line.lstrip(" \t"))
            line = "&#32;" * len(line[:prefix].expandtabs(4)) + line[prefix:]
        lines.append(line + "  " if line else "")
    return "\n".join(lines)


def groups_markdown(records, pdf_path, query, *, stale=False, unsaved=False, exported_at=None, only_highlights=False):
    now = exported_at or datetime.now().astimezone()
    name = PureWindowsPath(str(pdf_path)).stem
    scope = "Document" if query.get("scope") != "current_page" else f"Page {(query.get('page_index') or 0) + 1}"
    state = "PDF 已修改，本文件导出的是尚未重新加载的结果快照。" if stale else "当前已加载快照"
    if unsaved:
        state += "（加载时包含未保存修改）"
    lines = [f"# {markdown_literal(name).rstrip()} — Groups", "", f"- PDF：{markdown_literal(pdf_path).rstrip()}",
             f"- 导出时间：{now.strftime('%Y-%m-%d %H:%M:%S %z')}", f"- 范围：{scope}",
             f"- 条件关系：{query.get('mode', 'and').upper()}"]
    conditions = query.get("conditions", [])
    if not conditions:
        lines.append("- 筛选条件：无（显示范围内全部组）")
    for index, condition in enumerate(conditions, 1):
        flags = ", ".join(label for key, label in (("whole_word", "whole word"), ("regex", "regex")) if condition.get(key))
        if "case_sensitive" in condition:
            flags = ", ".join(filter(None, (flags, "case sensitive" if condition["case_sensitive"] else "ignore case")))
        value = markdown_literal(condition["text"]).replace("\n", " ").rstrip()
        lines.append(f"- term{index}：{value}" + (f"（{flags}）" if flags else ""))
    lines += [f"- 导出组数：{len(records)}", f"- 数据状态：{state}", ""]
    for index, record in enumerate(records, 1):
        root_text = record.get("root_text", "")
        heading = "组" if only_highlights else next((line.strip() for line in root_text.splitlines() if line.strip()), "Untitled group")[:90]
        page = record.get("page")
        lines += [f"## {index}. {markdown_literal(heading).rstrip()}", "",
                  f"- 页码：第 {page + 1} 页（物理页码）" if page is not None else "- 页码：未知",
                  f"- GroupID：{markdown_literal(record['group']).rstrip()}", ""]
        if not only_highlights:
            lines += ["### 根笔记", "", markdown_literal(root_text or "[根 FreeText 内容为空或不可用]"), ""]
        for member in record.get("members", []):
            if only_highlights and member.get("app_type") != "highlight":
                continue
            if member.get("is_root"):
                continue
            text = member.get("text", "")
            if member.get("app_type") == "highlight":
                content = markdown_literal(text or "[未提取到高亮原文]")
                lines += ["### 高亮原文", "", "\n".join("> " + line for line in content.split("\n")), ""]
                if member.get("text_error"):
                    lines += [markdown_literal(member["text_error"]), ""]
            else:
                lines += ["### 成员笔记", "", markdown_literal(text or "[成员内容不可用]"), ""]
        lines += ["---", ""]
    return "\n".join(lines)

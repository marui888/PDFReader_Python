"""Format independent Groups snapshot export; only-highlight output excludes FreeText."""
import json
from copy import deepcopy
from datetime import datetime
from pathlib import PureWindowsPath

from app.services.groups_filter import groups_markdown


def export_records(records, content):
    if content != "highlight":
        return deepcopy(records)
    result = []
    for record in records:
        members = [deepcopy(m) for m in record.get("members", []) if m.get("app_type") == "highlight"]
        if members:
            # Whitelist fields: never leak a FreeText-derived title/info into JSON.
            result.append(dict(group=record["group"], page=record.get("page"), members=[
                dict(app_type="highlight", text=m.get("text", ""), text_error=m.get("text_error", ""))
                for m in members]))
    return result


def render_export(records, pdf_path, query, format="md", content="all", *, stale=False, unsaved=False, exported_at=None):
    if format not in {"md", "json", "txt"} or content not in {"all", "highlight"}:
        raise ValueError("Unsupported Groups export option")
    selected = export_records(records, content)
    now = exported_at or datetime.now().astimezone()
    if format == "md":
        return groups_markdown(selected, pdf_path, query, stale=stale, unsaved=unsaved, exported_at=now,
                               only_highlights=content == "highlight"), len(selected)
    state = "PDF 已修改，本文件导出的是尚未重新加载的结果快照。" if stale else "当前已加载快照"
    if unsaved:
        state += "（加载时包含未保存修改）"
    metadata = dict(title=PureWindowsPath(pdf_path).stem + " — Groups", pdf=str(pdf_path),
                    exported_at=now.strftime("%Y-%m-%d %H:%M:%S %z"),
                    scope="Document" if query.get("scope") != "current_page" else f"Page {(query.get('page_index') or 0) + 1}",
                    mode=query.get("mode", "and").upper(), conditions=deepcopy(query.get("conditions", [])),
                    group_count=len(selected), state=state, content="Only Highlight" if content == "highlight" else "All")
    groups = []
    for index, record in enumerate(selected, 1):
        group = dict(number=index, group_id=record["group"], page=record["page"] + 1 if record.get("page") is not None else None,
                     members=[dict(type=m.get("app_type"), root=bool(m.get("is_root")), text=m.get("text", ""),
                                   error=m.get("text_error", "")) for m in record.get("members", [])])
        if content == "all":
            group["root_text"] = record.get("root_text", "")
            group["name"] = next((line.strip() for line in group["root_text"].splitlines() if line.strip()), "Untitled group")[:90]
        groups.append(group)
    if format == "json":
        return json.dumps(dict(version=1, metadata=metadata, groups=groups), ensure_ascii=False, indent=2) + "\n", len(groups)
    lines = [metadata["title"], "", f"PDF：{pdf_path}", f"导出时间：{metadata['exported_at']}",
             f"范围：{metadata['scope']}", f"条件关系：{metadata['mode']}"]
    if not metadata["conditions"]:
        lines.append("筛选条件：无（显示范围内全部组）")
    for index, condition in enumerate(metadata["conditions"], 1):
        flags = ", ".join(label for key, label in (("whole_word", "whole word"), ("regex", "regex")) if condition.get(key))
        if "case_sensitive" in condition:
            flags = ", ".join(filter(None, (flags, "case sensitive" if condition["case_sensitive"] else "ignore case")))
        lines.append(f"term{index}：{condition['text']}" + (f"（{flags}）" if flags else ""))
    lines += [f"导出组数：{len(groups)}", f"数据状态：{state}", f"导出内容：{metadata['content']}", ""]
    for group in groups:
        lines += [f"{group['number']}. {group.get('name', '组')}", f"页码：{group['page']}（物理页码）",
                  f"GroupID：{group['group_id']}", ""]
        if content == "all":
            lines += ["根笔记", group["root_text"] or "[根 FreeText 内容为空或不可用]", ""]
        for member in group["members"]:
            if member["root"]:
                continue
            highlight = member["type"] == "highlight"
            lines += ["高亮原文" if highlight else "成员笔记",
                      member["text"] or ("[未提取到高亮原文]" if highlight else "[成员内容不可用]"), ""]
            if member["error"]:
                lines += [member["error"], ""]
        lines += ["--------------------", ""]
    return "\n".join(lines), len(groups)

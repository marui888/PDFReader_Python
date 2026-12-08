from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re


JID_SUFFIX = re.compile(r"(?:_JID_\d{8}| \(Jid_\d{10}\))(?=_JOM$|$)", re.IGNORECASE)


def rename_suffixes(name: str) -> tuple[bool, bool]:
    stem = Path(name).stem
    return bool(JID_SUFFIX.search(stem)), bool(re.search(r"_JOM$", stem, re.IGNORECASE))


def set_rename_suffix(name: str, kind: str, enabled: bool) -> str:
    import secrets
    path = Path(name)
    stem, extension = path.stem, path.suffix
    if kind == "jid":
        if not enabled:
            stem = JID_SUFFIX.sub("", stem)
        elif not JID_SUFFIX.search(stem):
            suffix = f" (Jid_{secrets.randbelow(10**10):010d})"
            stem = stem[:-4] + suffix + stem[-4:] if re.search(r"_JOM$", stem, re.IGNORECASE) else stem + suffix
    else:
        stem = re.sub(r"_JOM$", "", stem, flags=re.IGNORECASE) + ("_JOM" if enabled else "")
    return stem + extension


def validate_pdf_filename(name: str) -> str:
    if (not name or name != name.strip() or name.endswith(".")
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or Path(name).suffix.casefold() != ".pdf"):
        raise ValueError("请输入有效的 PDF 文件名，保留 .pdf 扩展名，不能包含路径或首尾空白。")
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", name.split(".")[0], re.IGNORECASE):
        raise ValueError("文件名使用了 Windows 保留名称。")
    return name


def read_move_paths(list_path: str) -> list[tuple[Path, str]]:
    path = Path(list_path)
    if not list_path.strip() or not path.is_absolute():
        raise ValueError("请在 Settings 中设置 MoveToPathList，指定 TXT 文件的完整路径。")
    entries, seen = [], set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        text = line.strip()
        if not text:
            continue
        folder = Path(text)
        key = os.path.normcase(os.path.abspath(text))
        if key in seen:
            continue
        seen.add(key)
        reason = ""
        if not folder.is_absolute():
            reason = "需要完整路径"
        elif not folder.is_dir():
            reason = "目录不存在或无法访问"
        elif not os.access(folder, os.R_OK | os.W_OK):
            reason = "目录不可读写"
        entries.append((folder, reason))
    if not entries:
        raise ValueError("MoveToPathList 文件中没有目的地目录。")
    return entries


def check_relocation(source: Path, target: Path) -> None:
    validate_pdf_filename(target.name)
    if not source.is_file():
        raise FileNotFoundError(f"PDF 不存在：{source}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"目的地目录不存在：{target.parent}")
    if os.path.normcase(str(source.resolve())) == os.path.normcase(str(target.resolve())):
        raise ValueError("文件已经位于该路径，或新旧文件名相同。")
    if os.path.lexists(target):
        raise FileExistsError(f"目的地已存在同名文件，不会覆盖：{target}")


def find_markdown_companion(source: Path) -> Path | None:
    """Find only a same-directory, same-stem Markdown file."""
    matches = [path for path in source.parent.iterdir()
               if path.suffix.casefold() == ".md"
               and path.stem.casefold() == source.stem.casefold() and path.is_file()]
    if len(matches) > 1:
        raise ValueError("存在多个同名 MD 文件，无法确定联动改名的文件。")
    return matches[0] if matches else None


def check_markdown_relocation(source: Path, target: Path, markdown: Path | None) -> Path | None:
    if markdown is None:
        return None
    if (source.parent.resolve() != target.parent.resolve()
            or markdown.parent.resolve() != source.parent.resolve()
            or markdown.stem.casefold() != source.stem.casefold()
            or markdown.suffix.casefold() != ".md"):
        raise ValueError("MD 联动改名仅支持同目录下与 PDF 同名的 .md 文件。")
    if not markdown.is_file():
        raise FileNotFoundError(f"MD 文件不存在：{markdown}")
    destination = target.with_suffix(markdown.suffix)
    if os.path.lexists(destination):
        raise FileExistsError(f"目的地已存在同名文件，不会覆盖：{destination}")
    return destination


def rename_pdf_with_markdown(source: Path, target: Path, markdown: Path | None, progress) -> Path:
    """Rename the companion first; undo it if the PDF operation fails."""
    check_relocation(source, target)
    destination = check_markdown_relocation(source, target, markdown)
    if destination is None:
        return relocate_pdf(source, target, progress)
    os.rename(markdown, destination)
    try:
        return relocate_pdf(source, target, progress)
    except Exception as exc:
        try:
            if os.path.lexists(markdown):
                raise FileExistsError(f"原路径已被占用：{markdown}")
            os.rename(destination, markdown)
        except OSError as rollback:
            raise RuntimeError(f"{exc}\nMD 改名回滚失败：{rollback}\nMD 当前路径：{destination}") from exc
        raise


def relocate_pdf(source: Path, target: Path, progress) -> Path:
    """Copy exclusively, verify both files, then remove the closed source PDF."""
    check_relocation(source, target)
    if os.name == "nt" and source.parent == target.parent:
        # Windows rename refuses an existing destination and preserves file metadata.
        os.rename(source, target)
        return target
    before = source.stat()
    owned = False
    try:
        digest = hashlib.sha256()
        copied = 0
        with source.open("rb") as reader, target.open("xb") as writer:
            owned = True
            while chunk := reader.read(1024 * 1024):
                writer.write(chunk)
                digest.update(chunk)
                copied += len(chunk)
                progress("复制 PDF", copied, before.st_size)
            writer.flush()
            os.fsync(writer.fileno())
        for path, label in ((target, "校验目的地 PDF"), (source, "校验源 PDF")):
            check = hashlib.sha256()
            count = 0
            with path.open("rb") as reader:
                while chunk := reader.read(1024 * 1024):
                    check.update(chunk)
                    count += len(chunk)
                    progress(label, count, before.st_size)
            if check.digest() != digest.digest() or count != before.st_size:
                raise RuntimeError(f"文件校验失败：{path}")
        after = source.stat()
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise RuntimeError("源 PDF 在操作期间发生变化，操作已终止。")
        os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
        source.unlink()
        return target
    except Exception as exc:
        if owned and source.exists():
            try:
                target.unlink()
            except OSError as cleanup:
                raise RuntimeError(f"{exc}\n源文件仍保留；目的地副本无法清理：{target}\n{cleanup}") from None
        raise

@'
from pathlib import Path
import re

base = Path(r"C:\Users\ShubhamYadav\Documents\Claude Code\TCS Platform")
targets = [
    "Professional Fees Tool/src/FeeTool.App",
    "_Shared/ValuationSuite.UI",
]
out = base / "FeeToolApp_And_ValuationSuiteUI.md"
skip = {"bin", "obj", ".vs", ".git", ".idea", "packages", "node_modules", "testresults"}
bin_ext = {
    ".ico", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".tif", ".svgz",
    ".dll", ".exe", ".pdb", ".pdf", ".zip", ".7z", ".rar", ".tar", ".gz",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".db", ".sqlite", ".sqlite3",
    ".bin", ".dat", ".pyc", ".pyd", ".so", ".dylib", ".nupkg", ".snk", ".pfx",
}
lang_map = {
    ".cs": "csharp", ".xaml": "xml", ".axaml": "xml", ".csproj": "xml",
    ".props": "xml", ".targets": "xml", ".xml": "xml", ".resx": "xml",
    ".config": "xml", ".manifest": "xml", ".svg": "xml", ".json": "json",
    ".md": "markdown", ".css": "css", ".js": "javascript", ".ts": "typescript",
    ".html": "html", ".htm": "html", ".py": "python", ".ps1": "powershell",
    ".bat": "bat", ".cmd": "bat", ".yml": "yaml", ".yaml": "yaml", ".sql": "sql",
}

def fmt_size(n):
    return f"{n / 1024:.1f} KB" if n >= 1024 else f"{n} B"

def inspect_file(p):
    with p.open("rb") as fh:
        head = fh.read(8192)
    ext = p.suffix.lower()
    has_utf16_bom = head.startswith((b"\xff\xfe", b"\xfe\xff"))
    is_bin = (ext in bin_ext) or (not has_utf16_bom and b"\x00" in head)
    return is_bin, has_utf16_bom, p.stat().st_size

if not base.exists():
    raise FileNotFoundError(f"Base folder not found: {base}")

lines = ["# FeeTool.App & ValuationSuite.UI - Full Dump", ""]
text_count = 0
bin_count = 0

for rel_target in targets:
    tpath = base / rel_target
    lines += [f"## {rel_target}", ""]
    if not tpath.exists():
        lines += [f"*Folder not found: `{tpath}`*", ""]
        continue

    collected = []
    lines += ["### Folder Tree", "```text", f"+ {tpath.name}/"]

    def walk(path, depth=1):
        indent = "  " * depth
        items = [p for p in path.iterdir() if not (p.is_dir() and p.name.lower() in skip)]
        items.sort(key=lambda p: (p.is_file(), p.name.lower()))
        for p in items:
            if p.is_dir():
                lines.append(f"{indent}+ {p.name}/")
                walk(p, depth + 1)
            else:
                is_bin, is_utf16, size = inspect_file(p)
                if is_bin:
                    lines.append(f"{indent}- {p.name} [binary/image, {fmt_size(size)} - skipped]")
                else:
                    lines.append(f"{indent}- {p.name}")
                collected.append((p, is_bin, is_utf16, size))

    walk(tpath)
    lines += ["```", "", "### Files Content", ""]

    for p, is_bin, is_utf16, size in collected:
        rel = p.relative_to(base)
        lines.append(f"#### {rel}")
        if is_bin:
            ext_label = p.suffix.lower() or "no extension"
            lines += [f"*[Image/binary file skipped — {ext_label}, {fmt_size(size)}]*", ""]
            bin_count += 1
        else:
            enc = "utf-16" if is_utf16 else "utf-8-sig"
            content = p.read_text(encoding=enc, errors="replace").rstrip("\r\n")
            longest = max((len(m) for m in re.findall(r"`+", content)), default=0)
            fence = "`" * max(3, longest + 1)
            lang = lang_map.get(p.suffix.lower(), "text")
            lines += [f"{fence}{lang}", content, fence, ""]
            text_count += 1

out.write_text("\n".join(lines), encoding="utf-8")
print(f"Done! {text_count} text files dumped, {bin_count} binary/image files noted -> {out}")
'@ | python -

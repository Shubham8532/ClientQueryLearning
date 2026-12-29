@'
from pathlib import Path

root = Path.cwd()
out = root / "ClientQuery_AllCsCode.md"
skip = {"bin", "obj", ".vs", ".git", ".idea", "packages", "node_modules", "testresults"}
lines = ["# Client Query Automation - Structure & .cs Code", "", "## Folder Tree", "```text", f"+ {root.name}/"]
cs_files = []

def walk(path, depth=1):
    indent = "  " * depth
    items = [p for p in path.iterdir() if (p.is_dir() and p.name.lower() not in skip) or (p.is_file() and p.suffix.lower() == ".cs")]
    items.sort(key=lambda p: (p.is_file(), p.name.lower()))
    for p in items:
        if p.is_dir():
            lines.append(f"{indent}+ {p.name}/")
            walk(p, depth + 1)
        else:
            lines.append(f"{indent}- {p.name}")
            cs_files.append(p)

walk(root)
lines += ["```", "", "## .cs Files Content", ""]
for f in cs_files:
    rel = f.relative_to(root)
    lines += [f"### {rel}", "```csharp", f.read_text(encoding="utf-8-sig", errors="replace"), "```", ""]

out.write_text("\n".join(lines), encoding="utf-8")
print(f"Done! {len(cs_files)} .cs files saved -> {out}")
'@ | python -

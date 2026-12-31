from __future__ import annotations

import ast
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request
import tkinter as tk
from tkinter import scrolledtext, ttk

# ==================== CONFIG ====================
OLLAMA_BASE = "http://localhost:11434"
DEFAULT_MODEL = "llama3.1:8b"
DEFAULT_CTX = 8192
TIMEOUT_SEC = 900

# ==================== DARK THEME ====================
BG = "#1e1e1e"
PANEL = "#252526"
INPUT_BG = "#1a1a1a"
FG = "#d4d4d4"
MUTED = "#9a9a9a"
BORDER = "#3c3c3c"
BTN_CS = "#0e639c"
BTN_EXPLAIN = "#2e7d32"
BTN_STOP = "#b71c1c"
BTN_NEUTRAL = "#333337"

# ==================== PROMPTS ====================
FENCE = "`" * 3

PROMPT_CS_TO_PY = (
    "Convert the C# code below to clean, idiomatic Python 3.11+.\n\n"
    "Rules:\n"
    f"- Output ONLY valid Python code inside one {FENCE}python ... {FENCE} block. No prose before or after.\n"
    "- Convert EVERY class, method, property, and branch completely. Do NOT skip lines or write shortcuts like \"# ... rest of code\".\n"
    "- Preserve exact behavior: Decimal for C# decimal, // for C# integer division, and case-insensitive checks where used.\n"
    "- For .NET-only APIs (WPF, ClosedXML, EPPlus, PdfPig, etc.), add a clear `# TODO:` comment instead of inventing fake Python methods.\n\n"
    "--- C# CODE ---\n{code}"
)

PROMPT_EXPLAIN_PY = (
    "Explain the Python code below clearly and concisely. Do NOT rewrite or dump the full code.\n\n"
    "Output STRICTLY in these 4 short sections:\n\n"
    "## 1. What It Does\n"
    "- 1 to 2 plain sentences describing the overall purpose.\n\n"
    "## 2. Flow & Functions/Classes (max 15 bullets)\n"
    "- 1 short line per class/function showing inputs, outputs, and how data flows.\n"
    "- Skip basic if/for/try syntax narration.\n\n"
    "## 3. Important Logic & Edge Cases (max 6 bullets)\n"
    "- Highlight non-obvious behavior, state changes, regex/DB/file handling, or `# TODO:` gaps.\n\n"
    "## 4. Possible Bugs / Things to Double-Check (max 4 bullets)\n"
    "- Point out likely issues (float vs Decimal, division, missing error handling, silent skips), or say 'None spotted'.\n\n"
    "--- PYTHON CODE ---\n{code}"
)

FENCE_RE = re.compile(r"`{3}([a-zA-Z0-9_+-]*)[ \t]*\r?\n(.*?)`{3}", re.DOTALL)
PLACEHOLDER_RE = re.compile(
    r"(?m)^\s*#\s*(?:\.\.\.|…)"
    r"|#\s*(?:rest|remaining)\s+of\s+(?:the\s+)?(?:code|file|class|methods?|implementation)"
    r"|#\s*(?:other|remaining)\s+methods?\s+(?:omitted|skipped)"
    r"|#\s*similarly\s+for\b",
    re.IGNORECASE,
)


# ==================== HELPERS ====================
def est_tokens(text: str) -> int:
    return int(len(text) / 3.2) + 64


def extract_python(raw: str) -> tuple[str, bool]:
    matches = FENCE_RE.findall(raw)
    py_blocks = [body for lang, body in matches if lang.lower() in ("python", "py")]
    if py_blocks:
        return max(py_blocks, key=len).strip() + "\n", True
    generic = [body for lang, body in matches if lang.strip() == ""]
    if generic:
        return max(generic, key=len).strip() + "\n", True
    return raw.strip() + ("\n" if raw.strip() else ""), False


def validate_python(py_code: str, p_tok: int, num_ctx: int, done_reason: str) -> str | None:
    if p_tok >= num_ctx - 16:
        return f"Input truncated ({p_tok}/{num_ctx} tok) — bada code tha"
    if done_reason == "length":
        return "Output truncated (token limit hit)"
    if not py_code.strip():
        return "Empty Python output"
    ph = PLACEHOLDER_RE.search(py_code)
    if ph:
        return f"Placeholder shortcut mila ('{ph.group(0).strip()}')"
    try:
        ast.parse(py_code)
    except SyntaxError as exc:
        return f"Syntax error (L{exc.lineno}: {exc.msg})"
    return None


def fetch_models() -> list[str]:
    with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return [m["name"] for m in data.get("models", []) if m.get("name")]


def stream_ollama(
    model: str,
    prompt: str,
    num_ctx: int,
    num_predict: int,
    temperature: float,
    cancel_event: threading.Event,
    on_token,
) -> tuple[str, int, int, str, bool]:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": True,
        "keep_alive": "10m",
        "options": {
            "num_gpu": 0,          # CPU-only
            "num_ctx": num_ctx,
            "num_predict": num_predict,
            "temperature": temperature,
        },
    }
    req = urllib.request.Request(
        f"{OLLAMA_BASE}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )

    chunks: list[str] = []
    p_tok = 0
    e_tok = 0
    done_reason = ""
    cancelled = False

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            for raw_line in resp:
                if cancel_event.is_set():
                    cancelled = True
                    break
                if not raw_line.strip():
                    continue
                data = json.loads(raw_line.decode("utf-8", errors="replace"))
                if "error" in data:
                    raise RuntimeError(str(data["error"]))
                tok = data.get("response", "")
                if tok:
                    chunks.append(tok)
                    on_token(tok)
                if data.get("done"):
                    p_tok = int(data.get("prompt_eval_count", 0))
                    e_tok = int(data.get("eval_count", 0))
                    done_reason = str(data.get("done_reason", ""))
                    break
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace").strip()
        try:
            err_msg = json.loads(body).get("error", body)
        except json.JSONDecodeError:
            err_msg = body or str(exc)
        raise RuntimeError(f"Ollama HTTP {exc.code}: {err_msg}") from exc

    return "".join(chunks), p_tok, e_tok, done_reason, cancelled


# ==================== GUI ====================
class SimpleOllamaApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Local Ollama — C# -> Python & Explain")
        self.root.geometry("1120x660")
        self.root.minsize(820, 480)
        self.root.configure(bg=BG)

        self.ui_q: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.busy = False

        self.model_var = tk.StringVar(value=DEFAULT_MODEL)
        self.ctx_var = tk.StringVar(value=str(DEFAULT_CTX))
        self.in_title_var = tk.StringVar(value="Input (clipboard se aayega)")
        self.out_title_var = tk.StringVar(value="Output (live stream)")
        self.status_var = tk.StringVar(value="Ollama check ho raha hai...")

        self._setup_styles()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(40, self._poll_queue)
        threading.Thread(target=self._load_models_worker, daemon=True).start()

    def _setup_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Dark.TCombobox",
            fieldbackground=INPUT_BG,
            background=BTN_NEUTRAL,
            foreground=FG,
            arrowcolor=FG,
            bordercolor=BORDER,
            selectbackground=BTN_CS,
            selectforeground="#ffffff",
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", INPUT_BG)],
            foreground=[("readonly", FG)],
        )

    def _make_btn(self, parent: tk.Widget, text: str, cmd, bg: str, padx: int = 14) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg,
            fg="#ffffff",
            activebackground="#45454a",
            activeforeground="#ffffff",
            disabledforeground="#7a7a7a",
            relief="flat",
            bd=0,
            padx=padx,
            pady=7,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )

    def _make_pane(
        self,
        parent: tk.Widget,
        title_var: tk.StringVar,
        copy_fn=None,
        wrap: str = "none",
    ) -> tuple[tk.Frame, scrolledtext.ScrolledText]:
        frame = tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        hdr = tk.Frame(frame, bg=PANEL)
        hdr.pack(fill="x", padx=8, pady=(6, 4))
        tk.Label(hdr, textvariable=title_var, bg=PANEL, fg=FG, font=("Segoe UI", 9, "bold")).pack(side="left")

        if copy_fn is not None:
            tk.Button(
                hdr,
                text="Copy",
                command=copy_fn,
                bg=BTN_NEUTRAL,
                fg=FG,
                activebackground="#45454a",
                activeforeground="#ffffff",
                relief="flat",
                padx=10,
                pady=2,
                cursor="hand2",
                font=("Segoe UI", 8, "bold"),
            ).pack(side="right")

        box = scrolledtext.ScrolledText(
            frame,
            wrap=wrap,
            undo=True,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            selectbackground="#264f78",
            selectforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            font=("Consolas", 9),
        )
        box.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        return frame, box

    def _build_ui(self) -> None:
        top = tk.Frame(self.root, bg=PANEL, pady=8, padx=10)
        top.pack(fill="x")

        # 2 main buttons
        self.btn_cs_to_py = self._make_btn(top, "C#  ->  Python", lambda: self._run_from_clipboard("convert"), BTN_CS)
        self.btn_cs_to_py.pack(side="left", padx=(0, 8))

        self.btn_explain_py = self._make_btn(top, "Explain Python", lambda: self._run_from_clipboard("explain"), BTN_EXPLAIN)
        self.btn_explain_py.pack(side="left", padx=(0, 12))

        self.btn_stop = self._make_btn(top, "Stop", self._on_stop, BTN_STOP, padx=10)
        self.btn_stop.pack(side="left")
        self.btn_stop.config(state="disabled")

        # Model & context selector
        self.ctx_combo = ttk.Combobox(
            top,
            textvariable=self.ctx_var,
            values=["4096", "6144", "8192"],
            width=6,
            state="readonly",
            style="Dark.TCombobox",
        )
        self.ctx_combo.pack(side="right", padx=(4, 0))
        tk.Label(top, text="ctx:", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(side="right")

        self.model_combo = ttk.Combobox(
            top,
            textvariable=self.model_var,
            values=[DEFAULT_MODEL],
            width=18,
            style="Dark.TCombobox",
        )
        self.model_combo.pack(side="right", padx=(4, 12))
        tk.Label(top, text="Model:", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(side="right")

        # 2 side-by-side panes
        paned = tk.PanedWindow(self.root, orient="horizontal", bg=BG, sashwidth=6, bd=0)
        paned.pack(fill="both", expand=True, padx=8, pady=8)

        in_frame, self.in_box = self._make_pane(paned, self.in_title_var, wrap="none")
        out_frame, self.out_box = self._make_pane(paned, self.out_title_var, copy_fn=self._copy_output, wrap="none")

        paned.add(in_frame, minsize=300, stretch="always")
        paned.add(out_frame, minsize=380, stretch="always")

        # Status bar
        bar = tk.Frame(self.root, bg=PANEL, padx=10, pady=5)
        bar.pack(fill="x")
        self.status_lbl = tk.Label(bar, textvariable=self.status_var, bg=PANEL, fg=FG, anchor="w", font=("Segoe UI", 9))
        self.status_lbl.pack(side="left", fill="x", expand=True)
        tk.Label(bar, text="CPU-only (num_gpu=0)", bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="right")

    # ==================== ACTIONS ====================
    def _set_status(self, text: str, color: str = FG) -> None:
        self.status_var.set(text)
        self.status_lbl.config(fg=color)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.btn_cs_to_py.config(state=state)
        self.btn_explain_py.config(state=state)
        self.btn_stop.config(state="normal" if busy else "disabled")

    def _copy_output(self) -> None:
        text = self.out_box.get("1.0", "end-1c").strip()
        if not text:
            self._set_status("Output khali hai.", "#ffb74d")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()
        self._set_status("Output clipboard mein copy ho gaya — ab manually save kar lo.", "#81c784")

    def _on_stop(self) -> None:
        self.cancel_event.set()
        self._set_status("Rok raha hu (current token ke baad)...", "#ffb74d")

    def _on_close(self) -> None:
        self.cancel_event.set()
        self.root.destroy()

    def _run_from_clipboard(self, mode: str) -> None:
        if self.busy:
            return
        try:
            clip = self.root.clipboard_get()
        except tk.TclError:
            self._set_status("Clipboard mein koi text nahi mila.", "#ef9a9a")
            return

        if not clip.strip():
            self._set_status("Clipboard khali hai — pehle code copy karo.", "#ef9a9a")
            return

        lines = len(clip.splitlines())
        model = self.model_var.get().strip() or DEFAULT_MODEL
        num_ctx = int(self.ctx_var.get())

        self.in_box.delete("1.0", "end")
        self.in_box.insert("1.0", clip)
        self.out_box.delete("1.0", "end")

        if mode == "convert":
            self.in_title_var.set(f"Input — C# ({lines} lines)")
            self.out_title_var.set("Output — Converted Python")
            self.out_box.config(wrap="none")
        else:
            self.in_title_var.set(f"Input — Python ({lines} lines)")
            self.out_title_var.set("Output — Python Explanation")
            self.out_box.config(wrap="word")

        self.cancel_event.clear()
        self._set_busy(True)

        threading.Thread(
            target=self._worker,
            args=(mode, clip, model, num_ctx),
            daemon=True,
        ).start()

    # ==================== WORKERS ====================
    def _load_models_worker(self) -> None:
        try:
            models = fetch_models()
            if not models:
                self.ui_q.put(("status", "Ollama chal raha hai, par koi model pulled nahi mila.", "#ffb74d"))
                return
            chosen = DEFAULT_MODEL if DEFAULT_MODEL in models else models[0]
            self.ui_q.put(("models", models, chosen))
            self.ui_q.put(("status", f"Ready ({chosen}) — code copy karo aur button dabao.", "#81c784"))
        except Exception as exc:
            self.ui_q.put(("status", f"Ollama unreachable ({OLLAMA_BASE}): {exc}", "#ef9a9a"))

    def _worker(self, mode: str, code: str, model: str, num_ctx: int) -> None:
        q = self.ui_q
        t0 = time.perf_counter()

        try:
            if mode == "convert":
                prompt = PROMPT_CS_TO_PY.format(code=code)
                reserve_out = min(3584, max(900, int(est_tokens(code) * 0.8)))
                num_predict = 3584
                temperature = 0.1
                label = "C# -> Python"
            else:
                prompt = PROMPT_EXPLAIN_PY.format(code=code)
                reserve_out = 1500
                num_predict = 1500
                temperature = 0.2
                label = "Explain Python"

            in_tok = est_tokens(prompt)
            if (in_tok + reserve_out) > (num_ctx - 256):
                q.put((
                    "status",
                    f"Code bada hai ctx={num_ctx} ke liye (est ~{in_tok}+{reserve_out} tok). Chhota chunk bhejo ya ctx badhao.",
                    "#ef9a9a",
                ))
                return

            q.put(("status", f"{label} streaming (est ~{in_tok} input tok, CPU)...", "#64b5f6"))
            raw, p_tok, e_tok, done_reason, cancelled = stream_ollama(
                model=model,
                prompt=prompt,
                num_ctx=num_ctx,
                num_predict=num_predict,
                temperature=temperature,
                cancel_event=self.cancel_event,
                on_token=lambda tok: q.put(("append", tok)),
            )

            if cancelled:
                q.put(("status", "Stopped.", "#ffb74d"))
                return

            elapsed = time.perf_counter() - t0

            if mode == "convert":
                cleaned, had_fence = extract_python(raw)
                # Markdown backticks hata ke clean Python rakh do (truncated output as-is rehne do)
                if had_fence and done_reason != "length":
                    q.put(("set_out", cleaned))
                    check_target = cleaned
                else:
                    check_target = raw

                issue = validate_python(check_target, p_tok, num_ctx, done_reason)
                if issue:
                    q.put(("status", f"Warning ({elapsed:.1f}s): {issue}", "#ffb74d"))
                else:
                    q.put(("status", f"Done in {elapsed:.1f}s ({p_tok}+{e_tok} tok) — valid Python syntax. Copy karke save kar lo.", "#81c784"))
            else:
                if p_tok >= num_ctx - 16:
                    q.put(("status", f"Warning ({elapsed:.1f}s): Input truncate ho gaya ({p_tok}/{num_ctx} tok).", "#ffb74d"))
                elif done_reason == "length":
                    q.put(("status", f"Warning ({elapsed:.1f}s): Explanation beech mein ruk gaya (limit hit).", "#ffb74d"))
                elif not raw.strip():
                    q.put(("status", "Empty explanation mila.", "#ef9a9a"))
                else:
                    q.put(("status", f"Done in {elapsed:.1f}s ({p_tok}+{e_tok} tok).", "#81c784"))

        except (urllib.error.URLError, TimeoutError, RuntimeError, OSError, json.JSONDecodeError) as exc:
            q.put(("status", f"Error: {exc}", "#ef9a9a"))
        finally:
            q.put(("done", None))

    # ==================== UI QUEUE ====================
    def _poll_queue(self) -> None:
        appended = False
        try:
            while True:
                msg = self.ui_q.get_nowait()
                kind = msg[0]
                if kind == "models":
                    _, models, chosen = msg
                    self.model_combo["values"] = models
                    self.model_var.set(chosen)
                elif kind == "status":
                    self._set_status(msg[1], msg[2])
                elif kind == "append":
                    self.out_box.insert("end", msg[1])
                    appended = True
                elif kind == "set_out":
                    self.out_box.delete("1.0", "end")
                    self.out_box.insert("1.0", msg[1])
                elif kind == "done":
                    self._set_busy(False)
        except queue.Empty:
            pass
        if appended:
            self.out_box.see("end")
        self.root.after(40, self._poll_queue)


if __name__ == "__main__":
    app_root = tk.Tk()
    SimpleOllamaApp(app_root)
    app_root.mainloop()

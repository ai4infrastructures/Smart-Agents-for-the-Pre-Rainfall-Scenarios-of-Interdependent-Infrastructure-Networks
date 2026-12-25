"""IIN-PRS desktop interface for KGP-EFA and tool kit management."""

import ctypes
import os
import sys
import json
import queue
import threading
from datetime import datetime
import subprocess
import tkinter as tk
from functools import lru_cache
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from PIL import Image, ImageChops, ImageDraw, ImageTk

PROJECT_DIR = Path(__file__).resolve().parent
LOGO_FILE = PROJECT_DIR / "support" / "logo.png"
MODELS = ("GPT-6.2 sol", "GPT-6.2 astra")


NAVY = "#20364C"
INK = "#22394C"
MUTED = "#44596E"
PAPER = "#FFFFFF"
BG = "#EFF4F8"
EDGE = "#BBCDD9"
TEAL = "#17675F"
BLUE = "#365DA0"
SOFT = "#EAF0F6"
PANEL_EDGE = "#D3E0E9"
TINTS = {
    TEAL: ("#EDF9F6", "#C6EEE5", "#AEE3D7"),
    BLUE: ("#EFF4FF", "#D7E5FF", "#C3D9FC"),
    NAVY: (PAPER, SOFT, "#DBE6F0"),
}


def enable_windows_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            return


def clear_console(console):
    console.delete("1.0", tk.END)


class Session:
    def __init__(self, root, task, key):
        self.root, self.task, self.key = root, task, key
        self.ready = None
        self.busy = False
        self.outputs = {}
        self.buttons = []
        self.events = queue.Queue()
        root.protocol("WM_DELETE_WINDOW", self.close)

    def close(self):
        if self.busy:
            messagebox.showinfo("IIN-PRS", "Wait for the current module to finish.")
        else:
            self.root.destroy()

    def run(self, stage, output, model, temperature):
        if self.busy:
            return
        question = self.task.get("1.0", "end-1c").strip()
        api_key = self.key.get().strip()
        if not question or not api_key:
            messagebox.showerror("IIN-PRS", "Enter the task and the API key.")
            return
        if not model:
            messagebox.showerror("IIN-PRS", "Select the base LLM.")
            return
        if stage == "EFA" and (not self.ready or self.ready[1] != question):
            messagebox.showerror("IIN-PRS", "Run the KGP module for this task first.")
            return
        if stage == "KGP":
            folder = PROJECT_DIR / "runs" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            folder.mkdir(parents=True)
            clear_console(self.outputs["EFA"])
        else:
            folder = self.ready[0]
        self.ready = None
        self.busy = True
        clear_console(output)
        for widget in [*self.buttons, self.task, self.key]:
            widget.configure(state="disabled")
        request = dict(stage=stage, task=question, key=api_key, model=model, temperature=temperature)
        threading.Thread(target=self.process, args=(folder, request), daemon=True).start()
        self.root.after(75, self.render, stage, question, folder)

    def process(self, folder, request):
        code = 1
        try:
            python = Path(sys.executable)
            if python.name.lower() == 'pythonw.exe':
                python = python.with_name('python.exe')
            with subprocess.Popen(
                [str(python), "-B", "-u", "-X", "utf8", str(PROJECT_DIR / "support" / "worker.py")],
                cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ) as child:
                child.stdin.write(json.dumps(request) + "\n")
                child.stdin.close()
                for line in child.stdout:
                    self.events.put(line.replace(request["key"], "[redacted]"))
                code = child.wait()
        except Exception as error:
            self.events.put(str(error).replace(request["key"], "[redacted]") + "\n")
        self.events.put(code)

    def render(self, stage, question, folder):
        console = self.outputs[stage]
        while True:
            try:
                item = self.events.get_nowait()
            except queue.Empty:
                self.root.after(75, self.render, stage, question, folder)
                return
            if isinstance(item, int):
                self.busy = False
                for widget in [*self.buttons, self.task, self.key]:
                    widget.configure(state="normal")
                if item == 0 and stage == "KGP" and (folder / "plan.json").is_file():
                    self.ready = (folder, question)
                if item != 0:
                    messagebox.showerror("IIN-PRS", f"{stage} failed. See the module output.")
                return
            console.insert(tk.END, item)
            console.see(tk.END)


def extract_logo_icon(original_img):
    """Isolate the colored mark from the logo image."""
    rgba_img = original_img.convert("RGBA")
    hsv_img = rgba_img.convert("HSV")

    saturation = hsv_img.getchannel("S")
    value = hsv_img.getchannel("V")
    alpha = rgba_img.getchannel("A")

    saturation_mask = saturation.point(lambda x: 255 if x > 45 else 0)
    value_mask = value.point(lambda x: 255 if x > 110 else 0)
    alpha_mask = alpha.point(lambda x: 255 if x > 10 else 0)
    icon_mask = ImageChops.multiply(saturation_mask, value_mask)
    icon_mask = ImageChops.multiply(icon_mask, alpha_mask)

    bbox = icon_mask.getbbox()
    if bbox:
        pad = 6
        left = max(bbox[0] - pad, 0)
        top = max(bbox[1] - pad, 0)
        right = min(bbox[2] + pad, rgba_img.width)
        bottom = min(bbox[3] + pad, rgba_img.height)
        return rgba_img.crop((left, top, right, bottom))

    fallback_width = min(rgba_img.width, int(rgba_img.height * 0.95))
    return rgba_img.crop((0, 0, fallback_width, rgba_img.height))


def toggle_key_visibility(api_key_entry, key_button):
    if api_key_entry.cget("show") == "*":
        api_key_entry.config(show="")
        key_button.config(text="Hide key")
    else:
        api_key_entry.config(show="*")
        key_button.config(text="Show key")


def configure_window(win, title, width, height):
    win.title(title)
    win.configure(bg=BG)
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    w, h = min(width, sw - 36), min(height, sh - 102)
    win.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 2 - 26)}")
    win.minsize(min(1120, w), min(680, h))
    win.columnconfigure(0, weight=1)


class Typography:
    """Scale labels, controls and body text with the window."""

    def __init__(self, win, editor=False):
        self.body = tkfont.Font(win, family="Segoe UI")
        self.strong = tkfont.Font(win, family="Segoe UI", weight="bold")
        self.label = tkfont.Font(win, family="Segoe UI")
        self.control = tkfont.Font(win, family="Segoe UI", weight="bold")
        self.editor = editor
        self.size = None
        self.resize(int(win.geometry().split("x")[0]), win.winfo_height())
        win.bind(
            "<Configure>",
            lambda e: self.resize(e.width, e.height) if e.widget is win else None,
            add="+",
        )

    def resize(self, width, height):
        size = min(46, max(22, int(min(width / 44, height / (28 if self.editor else 26)))))
        if size == self.size:
            return
        self.size = size
        for f, n in [
            (self.body, size),
            (self.strong, size),
            (self.label, size - 2),
            (self.control, size - 2),
        ]:
            f.configure(size=-n)


def make_label(parent, text, font, color=INK, bg=PAPER, **opts):
    return tk.Label(
        parent, text=text, font=font, fg=color, bg=bg, anchor="w", padx=0, pady=0, bd=0, **opts
    )


@lru_cache(maxsize=48)
def render_icon(name, ink, size):
    u = 4
    im = Image.new("RGBA", (24 * u, 24 * u))
    draw = ImageDraw.Draw(im)

    def line(*points):
        draw.line([int(v * u) for v in points], fill=ink, width=2 * u, joint="curve")

    def ring(x, y, r):
        draw.ellipse(((x - r) * u, (y - r) * u, (x + r) * u, (y + r) * u), outline=ink, width=2 * u)

    def rect(a, b, c, d, radius=2):
        draw.rounded_rectangle((a * u, b * u, c * u, d * u), radius * u, outline=ink, width=2 * u)

    if name == "plan":
        line(10, 6, 5, 16)
        line(14, 6, 19, 16)
        line(7, 19, 17, 19)
        for x, y in [(12, 4), (4, 19), (20, 19)]:
            ring(x, y, 3.2)
    elif name == "loop":
        draw.arc((3 * u, 3 * u, 21 * u, 21 * u), 188, 345, fill=ink, width=2 * u)
        draw.arc((3 * u, 3 * u, 21 * u, 21 * u), 8, 165, fill=ink, width=2 * u)
        line(21, 4, 21, 10, 15, 10)
        line(3, 20, 3, 14, 9, 14)
    elif name == "task":
        rect(4, 2, 20, 22)
        line(8, 8, 16, 8)
        line(8, 12, 16, 12)
        line(8, 16, 13, 16)
    elif name == "folder":
        line(2, 18, 2, 5, 9, 5, 11, 8, 21, 8, 21, 11)
        line(2, 19, 5, 11, 23, 11, 20, 19, 2, 19)
    elif name == "tool":
        rect(2, 7, 22, 20)
        line(8, 7, 8, 4, 16, 4, 16, 7)
        line(2, 12, 22, 12)
        line(12, 11, 12, 15)
    elif name == "eye":
        line(1, 12, 5, 7, 9, 5, 15, 5, 19, 7, 23, 12, 19, 17, 15, 19, 9, 19, 5, 17, 1, 12)
        ring(12, 12, 3.5)
    elif name == "play":
        draw.polygon([(6 * u, 3 * u), (21 * u, 12 * u), (6 * u, 21 * u)], fill=ink)
    elif name == "plus":
        line(3, 12, 21, 12)
        line(12, 3, 12, 21)
    elif name == "clear":
        line(3, 6, 21, 6)
        line(9, 6, 9, 3, 15, 3, 15, 6)
        line(5, 6, 6, 21, 18, 21, 19, 6)
        line(10, 10, 10, 17)
        line(14, 10, 14, 17)
    return ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS))


class RoundedPanel(tk.Canvas):
    def __init__(self, parent, fill=PAPER, edge=PANEL_EDGE, radius=13):
        super().__init__(
            parent, bg=parent.cget("bg"), bd=0, highlightthickness=0, width=1, height=1, takefocus=0
        )
        self.fill, self.edge, self.radius = fill, edge, radius
        self.image_id = self.create_image(0, 0, anchor="nw")
        self.bind("<Configure>", self.paint)

    def paint(self, event=None):
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 3:
            return
        r = min(self.radius, w // 2, h // 2)
        im = Image.new("RGB", (w, h), self.fill)
        ImageDraw.Draw(im).rectangle((0, 0, w - 1, h - 1), outline=self.edge)
        corner = Image.new("RGB", (r * 4, r * 4), self.cget("bg"))
        ImageDraw.Draw(corner).rounded_rectangle(
            (0, 0, r * 8 - 1, r * 8 - 1), r * 4, fill=self.fill, outline=self.edge, width=4
        )
        corner = corner.resize((r, r), Image.Resampling.LANCZOS)
        for pos in ((0, 0), (0, h - r), (w - r, h - r), (w - r, 0)):
            im.paste(corner, pos)
            corner = corner.transpose(Image.Transpose.ROTATE_90)
        self.image = ImageTk.PhotoImage(im)
        self.itemconfigure(self.image_id, image=self.image)


def build_banner(win, title, fonts):
    band = tk.Frame(win, bg=PAPER)
    band.grid(row=0, column=0, sticky="ew")
    try:
        with Image.open(LOGO_FILE) as img:
            icon = extract_logo_icon(img)
            icon.thumbnail((42, 42), Image.Resampling.LANCZOS)
            band.photo = ImageTk.PhotoImage(icon)
        tk.Label(band, image=band.photo, bd=0, bg=PAPER).pack(side="left", padx=(20, 0))
    except OSError:
        pass
    heading = make_label(band, title, fonts.strong, NAVY, justify="left")
    heading.pack(side="left", padx=14, pady=9)
    band.bind(
        "<Configure>", lambda event: heading.configure(wraplength=max(300, event.width - 100))
    )
    tk.Frame(win, bg=PANEL_EDGE, height=1).grid(row=0, column=0, sticky="sew")


def make_button(parent, text, command, fonts, accent=None, icon=None):
    ink = accent or NAVY
    _, normal, hover = TINTS[ink]
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        font=fonts.control,
        bg=normal,
        fg=ink,
        activebackground=hover,
        activeforeground=ink,
        cursor="hand2",
        relief="flat",
        bd=0,
        highlightthickness=0,
        padx=10,
        pady=0,
    )
    if icon:

        def scale_icon(event):
            size = max(17, int(fonts.size * 0.78))
            if getattr(btn, "symbol_size", 0) != size:
                btn.symbol_size = size
                btn.configure(image=render_icon(icon, ink, size), compound="left")

        btn.bind("<Configure>", scale_icon)
    btn.bind("<Enter>", lambda e: btn.configure(bg=hover))
    btn.bind("<Leave>", lambda e: btn.configure(bg=normal))
    return btn


def make_heading(parent, title, fonts, icon, color=NAVY, bg=PAPER):
    item = make_label(parent, title, fonts.strong, color, bg)

    def scale_icon(event):
        size = max(20, int(fonts.size * 0.94))
        if getattr(item, "symbol_size", 0) != size:
            item.symbol_size = size
            item.configure(image=render_icon(icon, color, size), compound="left", padx=7)

    item.bind("<Configure>", scale_icon)
    return item


def make_entry(parent, fonts, **kwargs):
    return ttk.Entry(parent, style="Field.TEntry", width=1, font=fonts.body, **kwargs)


class ToolDescription(tk.Text):
    """Read a multiline description as a single string for tool registration."""

    def get(self, *args):
        if args:
            return super().get(*args)
        return " ".join(super().get("1.0", "end-1c").splitlines())


class OutputLog(tk.Text):
    """Keep the last nonempty line visible."""

    def see(self, index):
        if index == tk.END and self.get("end-2c", "end-1c") == "\n":
            self.yview("end-2c")
        else:
            super().see(index)


def make_text_area(parent, fonts, description=False, log=False, rows=1):
    widget = ToolDescription if description else (OutputLog if log else tk.Text)
    box = widget(
        parent,
        font=fonts.body,
        wrap="word",
        height=rows,
        width=1,
        undo=not log,
        bd=0,
        relief="flat",
        padx=9,
        pady=3,
        fg=INK,
        bg="#F7FAFD" if log else PAPER,
        highlightthickness=1,
        highlightbackground=EDGE,
        highlightcolor=BLUE,
        insertbackground=NAVY,
        selectbackground="#D4E6FC",
        selectforeground=INK,
    )
    if description:
        box.bind("<Tab>", lambda e: (box.tk_focusNext().focus_set(), "break")[1])
        box.bind("<Shift-Tab>", lambda e: (box.tk_focusPrev().focus_set(), "break")[1])
    return box


def build_panel(parent, row, col=0, pad=(16, 16), bottom=10):
    surface = RoundedPanel(parent)
    surface.grid(row=row, column=col, sticky="nsew", padx=pad, pady=(0, bottom))
    surface.columnconfigure(0, weight=1)
    surface.rowconfigure(0, weight=1)
    shell = tk.Frame(surface, bg=PAPER)
    shell.grid(row=0, column=0, sticky="nsew", padx=17, pady=11)
    shell.columnconfigure(0, weight=1)
    return shell


def browse_file(entry, file_type, pattern):
    path = filedialog.askopenfilename(filetypes=[(file_type, pattern)])
    if path:
        entry.delete(0, tk.END)
        entry.insert(0, path)


def open_tool_editor(root):
    editor_window = tk.Toplevel(root)
    configure_window(editor_window, "Tool Kit Update Interface", 1420, 920)
    fonts = editor_window.fonts = Typography(editor_window, editor=True)
    build_banner(editor_window, "Update IIN-PRS tool kit", fonts)
    editor_window.rowconfigure(2, weight=1)

    def save_tool():
        if root.session.busy:
            return
        try:
            from support.tool_editor import save_extension
            save_extension(python_file_entry.get(), function_entry.get(), graph_file_entry.get(),
                           [widget.get() for widget in editors])
            root.session.ready = None
        except (OSError, SyntaxError, TypeError, KeyError, ValueError) as error:
            messagebox.showerror("Error", str(error))
            return
        messagebox.showinfo("Update Successful", "The tool has been updated successfully!")

    upload = build_panel(editor_window, 1)
    upload.master.grid_configure(pady=(12, 10))
    upload.columnconfigure(0, weight=0, minsize=0)
    upload.columnconfigure(1, weight=1)
    make_heading(upload, "Tool Upload", fonts, "folder", TEAL).grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 6)
    )
    make_label(upload, "Python file (.py)", fonts.label, MUTED).grid(row=1, column=0, sticky="w")
    python_file_entry = make_entry(upload, fonts)
    python_file_entry.grid(row=1, column=1, sticky="ew")
    make_button(
        upload,
        "Browse",
        lambda: browse_file(python_file_entry, "Python files", "*.py"),
        fonts,
        icon="folder",
    ).grid(row=1, column=2, padx=(10, 0), sticky="ns")
    make_label(upload, "Function name", fonts.label, MUTED).grid(
        row=2, column=0, sticky="w", pady=(8, 0)
    )
    function_entry = make_entry(upload, fonts)
    function_entry.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(8, 0))

    desc = build_panel(editor_window, 2)
    desc.columnconfigure(0, weight=0, minsize=0)
    desc.columnconfigure(1, weight=1)
    make_heading(desc, "Tool Description", fonts, "task", BLUE).grid(
        row=0, column=0, columnspan=2, sticky="w"
    )
    editors = []
    for i, title in enumerate(("Purpose", "Input", "Output", "Effect"), 1):
        desc.rowconfigure(i, weight=7 if i in (2, 3) else 1)
        make_label(desc, title, fonts.label, MUTED).grid(row=i, column=0, sticky="nw", pady=(12, 0))
        box = make_text_area(desc, fonts, description=True)
        box.grid(row=i, column=1, sticky="nsew", pady=(7, 0))
        editors.append(box)
    purpose_entry, input_entry, output_entry, effect_entry = editors

    graph = build_panel(editor_window, 3)
    graph.columnconfigure(0, weight=0)
    graph.columnconfigure(1, weight=1)
    graph_title = make_label(graph, "Tool graph (.json)", fonts.label, MUTED)
    graph_title.grid(row=0, column=0, sticky="w")

    def align_editor_labels(event=None):
        width = fonts.label.measure("Tool graph (.json)") + 28
        for section in (upload, desc, graph):
            section.columnconfigure(0, minsize=width)

    editor_window.bind(
        "<Configure>",
        lambda e: align_editor_labels() if e.widget is editor_window else None,
        add="+",
    )
    align_editor_labels()
    graph_file_entry = make_entry(graph, fonts)
    graph_file_entry.grid(row=0, column=1, sticky="ew")
    make_button(
        graph,
        "Browse",
        lambda: browse_file(graph_file_entry, "JSON files", "*.json"),
        fonts,
        icon="folder",
    ).grid(row=0, column=2, sticky="ns", padx=(10, 0))
    make_button(editor_window, "Add tool to the tool kit", save_tool, fonts, TEAL, "plus").grid(
        row=4, column=0, sticky="e", padx=16, pady=(0, 12), ipady=3
    )


def build_module_panel(parent, column, title, abbreviation, accent, fonts, session):
    box = build_panel(parent, 0, column, (16, 7) if column == 0 else (7, 16), 14)
    tint = TINTS[accent][0]
    header = tk.Frame(box, bg=tint)
    header.grid(row=0, column=0, sticky="ew", pady=(0, 9))
    icon = tk.Label(header, bg=tint, bd=0)
    icon.pack(side="left", padx=(16, 10))
    heading = make_label(header, title, fonts.strong, accent, tint, justify="left")
    heading.pack(side="left", fill="x", expand=True, pady=5, padx=(0, 6))

    def layout_module_header(event):
        size = int(fonts.size * 1.14)
        available = header.winfo_width()
        compact = (
            fonts.strong.measure("Execution, Feedback, and Adjustment") + size + 40 > available
        )
        if compact:
            icon.pack_forget()
        else:
            icon.configure(image=render_icon("plan" if column == 0 else "loop", accent, size))
            if not icon.winfo_manager():
                icon.pack(side="left", padx=(16, 10), before=heading)
        heading.pack_configure(padx=(11 if compact else 0, 6))
        heading.configure(wraplength=max(200, available - (18 if compact else size + 38)))

    header.bind("<Configure>", layout_module_header)
    parent.winfo_toplevel().bind(
        "<Configure>",
        lambda e: layout_module_header(e) if e.widget is parent.winfo_toplevel() else None,
        add="+",
    )
    params = tk.Frame(box, bg=PAPER)
    params.grid(row=1, column=0, sticky="ew")
    for index in (0, 1):
        params.columnconfigure(index, weight=1, uniform="fields")
    make_label(params, "Select base LLM", fonts.label, MUTED).grid(row=0, column=0, sticky="w")
    make_label(params, "Temperature", fonts.label, MUTED).grid(
        row=0, column=1, sticky="w", padx=(7, 0)
    )
    model_selector = ttk.Combobox(
        params,
        font=fonts.body,
        width=1,
        state="readonly",
        values=MODELS,
        style="Field.TCombobox",
    )
    model_selector.grid(row=1, column=0, sticky="ew", pady=(3, 0), padx=(0, 7))
    temperature_entry = make_entry(params, fonts)
    temperature_entry.grid(row=1, column=1, sticky="ew", padx=(7, 0), pady=(3, 0))
    buttons = tk.Frame(box, bg=PAPER)
    buttons.grid(row=3, column=0, sticky="ew", pady=(9, 0))
    buttons.columnconfigure(0, weight=1)
    output = make_text_area(box, fonts, log=True, rows=1)
    output.grid(row=2, column=0, sticky="nsew", pady=(9, 0))
    box.rowconfigure(2, weight=1)
    session.outputs[abbreviation] = output
    run_button = make_button(
        buttons, f"Run {abbreviation} module",
        lambda: session.run(abbreviation, output, model_selector.get(), temperature_entry.get()),
        fonts, accent, "play"
    )
    run_button.grid(row=0, column=0, sticky="ew")
    session.buttons.append(run_button)
    make_button(buttons, "Clear Output", lambda: clear_console(output), fonts, icon="clear").grid(
        row=0, column=1, padx=(10, 0)
    )


def create_application():
    enable_windows_dpi_awareness()
    for name, dirname in (("TCL_LIBRARY", "tcl8.6"), ("TK_LIBRARY", "tk8.6")):
        path = Path(sys.base_prefix) / "tcl" / dirname
        if path.is_dir():
            os.environ.setdefault(name, str(path))
    root = tk.Tk()
    root.tk.call("tk", "scaling", 1.0)
    configure_window(root, "IIN-PRS | KGP-EFA", 1440, 850)
    fonts = Typography(root)
    root.option_add("*TCombobox*Listbox.font", fonts.body)
    style = ttk.Style(root)
    style.theme_use("clam")
    for kind in ("Field.TEntry", "Field.TCombobox"):
        style.configure(
            kind,
            padding=(9, 4),
            foreground=INK,
            fieldbackground=PAPER,
            bordercolor=EDGE,
            lightcolor=PAPER,
            darkcolor=PAPER,
            background="#F2F6FA",
            arrowsize=18,
            arrowcolor=NAVY,
        )
        style.map(kind, fieldbackground=[("readonly", PAPER)], bordercolor=[("focus", BLUE)])
    build_banner(
        root, "IIN-PRS  |  Interdependent Infrastructure Networks in Pre-Rainfall Scenarios", fonts
    )
    root.rowconfigure(1, weight=0)
    root.rowconfigure(2, weight=2)
    task = build_panel(root, 1)
    task.master.grid_configure(pady=(12, 12))
    task.rowconfigure(1, weight=1)
    tools = tk.Frame(task, bg=PAPER)
    tools.grid(row=0, column=0, sticky="ew")
    tools.columnconfigure(0, weight=1)
    make_heading(tools, "Task Input", fonts, "task").grid(row=0, column=0, sticky="w")
    task_input = make_text_area(task, fonts, rows=3)
    task_input.grid(row=1, column=0, sticky="nsew", pady=(8, 9))
    access = tk.Frame(task, bg=PAPER)
    access.grid(row=2, column=0, sticky="ew")
    access.columnconfigure(1, weight=1)
    make_label(access, "API key", fonts.label, MUTED).grid(row=0, column=0, padx=(0, 14))
    api_key_entry = make_entry(access, fonts, show="*")
    api_key_entry.grid(row=0, column=1, sticky="ew")
    key_button = make_button(
        access,
        "Show key",
        lambda: toggle_key_visibility(api_key_entry, key_button),
        fonts,
        icon="eye",
    )
    key_button.grid(row=0, column=2, padx=(10, 0), sticky="ns")
    make_button(
        tools,
        "Update IIN-PRS tool kit (optional)",
        lambda: open_tool_editor(root),
        fonts,
        None,
        "tool",
    ).grid(row=0, column=1)
    root.session = Session(root, task_input, api_key_entry)
    modules = tk.Frame(root, bg=BG)
    modules.grid(row=2, column=0, sticky="nsew")
    for col in (0, 1):
        modules.columnconfigure(col, weight=1, uniform="module")
    modules.rowconfigure(0, weight=1)
    build_module_panel(
        modules,
        0,
        "Knowledge Graph-driven Planning\n(KGP) module",
        "KGP",
        TEAL,
        fonts,
        root.session,
    )
    build_module_panel(
        modules,
        1,
        "Execution, Feedback, and Adjustment\n(EFA) module",
        "EFA",
        BLUE,
        fonts,
        root.session,
    )
    root.fonts = fonts
    return root


if __name__ == "__main__":
    create_application().mainloop()

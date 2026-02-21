"""
app.py  –  Question Extractor Desktop Application
Built with CustomTkinter for a modern, premium look.

Tabs:
  1. Upload   – Pick an .idml file and run AI extraction + DB save
  2. Questions – View all questions in a scrollable table; highlight duplicates
  3. Settings  – Configure DB credentials, API key, and similarity threshold
"""

import os
import sys
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk
from dotenv import load_dotenv, set_key

# ── resolve paths relative to this file ────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
load_dotenv(dotenv_path=ENV_PATH)

# ── local modules ────────────────────────────────────────────────────────────
sys.path.insert(0, BASE_DIR)
import idml_parser
import pdf_parser
import ai_extractor
import db_handler

# ── theme ────────────────────────────────────────────────────────────────────
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# palette
C_BG        = "#0f1117"
C_SIDEBAR   = "#161b27"
C_CARD      = "#1c2333"
C_ACCENT    = "#4f8ef7"
C_ACCENT2   = "#7c5cbf"
C_SUCCESS   = "#22c55e"
C_WARN      = "#f59e0b"
C_DANGER    = "#ef4444"
C_TEXT      = "#e2e8f0"
C_MUTED     = "#64748b"

# highlight colours for duplicate groups
DUP_COLOURS = [
    "#f59e0b",  # amber   – text-match default / group 0
    "#ec4899",  # pink
    "#8b5cf6",  # purple
    "#06b6d4",  # cyan
    "#f97316",  # orange
    "#84cc16",  # lime
    "#14b8a6",  # teal
    "#a855f7",  # violet
]


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  Main Application Window                                                ║
# ╚══════════════════════════════════════════════════════════════════════════╝

class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Question Extractor")
        self.geometry("1280x800")
        self.minsize(960, 640)
        self.configure(fg_color=C_BG)

        # state
        self._questions: list[dict] = []       # currently displayed rows
        self._all_questions: list[dict] = []   # cached original rows for filtering
        self._dup_map:  dict[int, int]  = {}   # row-index → group colour index
        self._selected_file: str = ""
        self._running = False
        self._show_duplicates_var = ctk.BooleanVar(value=True)

        # Extraction options
        self._area_var = ctk.StringVar(value="Entire Page")
        self._english_only_var = ctk.BooleanVar(value=True)
        self._start_page_var = ctk.StringVar(value="1")
        self._end_page_var = ctk.StringVar(value="")

        # ── layout: sidebar + content ───────────────────────────────────────
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_content()

        # start on Upload tab
        self._show_tab("upload")

    # ────────────────────────────────────────────────────────────────────────
    #  Sidebar
    # ────────────────────────────────────────────────────────────────────────
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=C_SIDEBAR, width=230, corner_radius=0)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_rowconfigure(10, weight=1)

        # Logo / title
        logo_frame = ctk.CTkFrame(sb, fg_color="transparent")
        logo_frame.grid(row=0, column=0, padx=20, pady=(30, 10), sticky="w")

        ctk.CTkLabel(
            logo_frame,
            text="⬡",
            font=("Segoe UI", 32, "bold"),
            text_color=C_ACCENT,
        ).pack(side="left", padx=(0, 10))

        title_f = ctk.CTkFrame(logo_frame, fg_color="transparent")
        title_f.pack(side="left")
        ctk.CTkLabel(title_f, text="Question", font=("Segoe UI", 15, "bold"),
                     text_color=C_TEXT).pack(anchor="w")
        ctk.CTkLabel(title_f, text="Extractor", font=("Segoe UI", 15, "bold"),
                     text_color=C_ACCENT).pack(anchor="w")

        ctk.CTkFrame(sb, height=1, fg_color="#2d3748").grid(
            row=1, column=0, padx=16, pady=(10, 20), sticky="ew")

        # Nav buttons
        self._nav_btns: dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("upload",    "📤  Upload File"),
            ("questions", "📋  View Questions"),
            ("duplog",    "📊  Duplicate Log"),
            ("settings",  "⚙️   Settings"),
        ]
        for row_i, (key, label) in enumerate(nav_items, start=2):
            btn = ctk.CTkButton(
                sb, text=label, anchor="w",
                font=("Segoe UI", 14), height=44,
                fg_color="transparent", hover_color="#2d3748",
                text_color=C_MUTED,
                corner_radius=8,
                command=lambda k=key: self._show_tab(k),
            )
            btn.grid(row=row_i, column=0, padx=12, pady=3, sticky="ew")
            self._nav_btns[key] = btn

        # Bottom version label
        ctk.CTkLabel(sb, text="v1.0.0", font=("Segoe UI", 11),
                     text_color=C_MUTED).grid(row=11, column=0, pady=16)

    # ────────────────────────────────────────────────────────────────────────
    #  Content area
    # ────────────────────────────────────────────────────────────────────────
    def _build_content(self):
        self._content = ctk.CTkFrame(self, fg_color=C_BG, corner_radius=0)
        self._content.grid(row=0, column=1, sticky="nsew")
        self._content.grid_columnconfigure(0, weight=1)
        self._content.grid_rowconfigure(0, weight=1)

        self._frames: dict[str, ctk.CTkFrame] = {}
        self._build_upload_tab()
        self._build_questions_tab()
        self._build_duplog_tab()
        self._build_settings_tab()

    def _show_tab(self, key: str):
        for k, frame in self._frames.items():
            frame.grid_remove()
        self._frames[key].grid(row=0, column=0, sticky="nsew", padx=0, pady=0)

        for k, btn in self._nav_btns.items():
            if k == key:
                btn.configure(fg_color="#2d3748", text_color=C_ACCENT)
            else:
                btn.configure(fg_color="transparent", text_color=C_MUTED)

        if key == "questions":
            self._load_questions()
        if key == "duplog":
            self._load_duplog()

    # ────────────────────────────────────────────────────────────────────────
    #  Upload Tab
    # ────────────────────────────────────────────────────────────────────────
    def _build_upload_tab(self):
        f = ctk.CTkFrame(self._content, fg_color=C_BG)
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(3, weight=1)
        self._frames["upload"] = f

        # Header
        _header(f, "Upload File (IDML or PDF)", "Parse an InDesign IDML or PDF and extract MCQs via Mistral AI", row=0)

        # Drop zone card
        card = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=16)
        card.grid(row=1, column=0, padx=32, pady=(0, 16), sticky="ew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(card, text="📂", font=("Segoe UI", 48)).grid(
            row=0, column=0, pady=(28, 4))
        self._file_label = ctk.CTkLabel(
            card,
            text="No file selected",
            font=("Segoe UI", 13),
            text_color=C_MUTED,
        )
        self._file_label.grid(row=1, column=0, pady=(0, 16))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=2, column=0, pady=(0, 24))

        ctk.CTkButton(
            btn_row, text="Browse File", width=160, height=40,
            font=("Segoe UI", 13, "bold"),
            fg_color=C_ACCENT, hover_color="#3a75e8",
            command=self._browse_file,
        ).pack(side="left", padx=6)

        # Options Frame
        opts_f = ctk.CTkFrame(card, fg_color="transparent")
        opts_f.grid(row=3, column=0, pady=(0, 24), padx=20)

        ctk.CTkLabel(opts_f, text="Area:", font=("Segoe UI", 12)).pack(side="left", padx=(0, 4))
        self._area_combo = ctk.CTkComboBox(
            opts_f, values=["Entire Page", "Left Side", "Right Side"],
            variable=self._area_var, width=140, height=32,
            font=("Segoe UI", 12)
        )
        self._area_combo.pack(side="left", padx=(0, 16))

        self._english_chk = ctk.CTkCheckBox(
            opts_f, text="English Only", variable=self._english_only_var,
            font=("Segoe UI", 12), checkbox_width=20, checkbox_height=20,
            hover_color=C_ACCENT, fg_color=C_ACCENT
        )
        self._english_chk.pack(side="left", padx=(0, 16))

        ctk.CTkLabel(opts_f, text="Pages:", font=("Segoe UI", 12)).pack(side="left", padx=(0, 4))
        self._start_page_ent = ctk.CTkEntry(
            opts_f, textvariable=self._start_page_var, width=40, height=28,
            font=("Segoe UI", 12)
        )
        self._start_page_ent.pack(side="left", padx=(0, 4))
        ctk.CTkLabel(opts_f, text="to", font=("Segoe UI", 12)).pack(side="left", padx=(0, 4))
        self._end_page_ent = ctk.CTkEntry(
            opts_f, textvariable=self._end_page_var, width=40, height=28,
            font=("Segoe UI", 12), placeholder_text="End"
        )
        self._end_page_ent.pack(side="left")

        self._extract_btn = ctk.CTkButton(
            btn_row, text="Extract & Save", width=180, height=40,
            font=("Segoe UI", 13, "bold"),
            fg_color=C_SUCCESS, hover_color="#16a34a",
            command=self._start_extraction,
            state="disabled",
        )
        self._extract_btn.pack(side="left", padx=6)

        # Progress bar
        prog_frame = ctk.CTkFrame(f, fg_color="transparent")
        prog_frame.grid(row=2, column=0, padx=32, sticky="ew", pady=(0, 8))
        prog_frame.grid_columnconfigure(0, weight=1)

        self._progress_bar = ctk.CTkProgressBar(
            prog_frame, mode="determinate", height=6,
            fg_color="#2d3748", progress_color=C_ACCENT,
        )
        self._progress_bar.grid(row=0, column=0, sticky="ew")
        self._progress_bar.set(0)

        self._progress_label = ctk.CTkLabel(
            prog_frame, text="", font=("Segoe UI", 11), text_color=C_MUTED)
        self._progress_label.grid(row=1, column=0, sticky="w", pady=(4, 0))

        # Log area
        log_card = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=12)
        log_card.grid(row=3, column=0, padx=32, pady=(0, 24), sticky="nsew")
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(log_card, text="Extraction Log", font=("Segoe UI", 12, "bold"),
                     text_color=C_MUTED).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 4))

        self._log_box = ctk.CTkTextbox(
            log_card,
            font=("Cascadia Code", 11),
            fg_color="#0d1117",
            text_color="#7ee787",
            corner_radius=8,
            state="disabled",
        )
        self._log_box.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")

    def _browse_file(self):
        path = filedialog.askopenfilename(
            title="Select IDML or PDF File",
            filetypes=[
                ("Supported Files", "*.idml *.pdf"),
                ("InDesign IDML", "*.idml"),
                ("PDF Files", "*.pdf"),
                ("All files", "*.*")
            ],
        )
        if path:
            self._selected_file = path
            self._file_label.configure(
                text=os.path.basename(path), text_color=C_TEXT)
            self._extract_btn.configure(state="normal")

    def _start_extraction(self):
        if self._running:
            return
        self._running = True
        self._extract_btn.configure(state="disabled", text="Extracting …")
        self._log("─" * 56)
        self._log(f"File: {os.path.basename(self._selected_file)}")
        self._log(f"Options: {self._area_var.get()}, English Only: {self._english_only_var.get()}")
        self._log("Parsing file content …")
        self._progress_bar.set(0)
        threading.Thread(target=self._run_extraction, daemon=True).start()

    def _run_extraction(self):
        try:
            # Validate file still exists
            if not os.path.exists(self._selected_file):
                raise FileNotFoundError(f"Selected file no longer exists: {self._selected_file}")
            
            ext = os.path.splitext(self._selected_file)[1].lower()
            area_val = self._area_var.get().split(" ")[0].lower() # "entire", "left", "right"
            eng_only = self._english_only_var.get()

            try:
                start_p = int(self._start_page_var.get())
            except:
                start_p = 1
            try:
                end_p = int(self._end_page_var.get()) if self._end_page_var.get().strip() else None
            except:
                end_p = None

            if ext == ".pdf":
                stories = pdf_parser.parse_pdf(
                    self._selected_file, area=area_val, cleanup_non_english=eng_only,
                    start_page=start_p, end_page=end_p
                )
                self._log(f"Extracted {len(stories)} page(s) from PDF.")
            else:
                stories = idml_parser.parse_idml(
                    self._selected_file, area=area_val, cleanup_non_english=eng_only,
                    start_page=start_p, end_page=end_p
                )
                self._log(f"Found {len(stories)} story file(s) in IDML.")

            # Filter out stories that are too short before parallelising
            valid = [(si, s) for si, s in enumerate(stories) if len(s["text"]) >= 50]
            skipped = len(stories) - len(valid)
            if skipped:
                self._log(f"  Skipped {skipped} story file(s) (text too short).")

            total_stories = len(valid)
            story_workers = int(os.getenv("STORY_WORKERS", "3"))
            chunk_workers = int(os.getenv("CHUNK_WORKERS", "4"))
            self._log(
                f"  Running {min(story_workers, max(total_stories,1))} story worker(s), "
                f"{chunk_workers} chunk worker(s) each."
            )

            # results[original_si] = list[dict]
            story_results: dict[int, list] = {}
            lock = threading.Lock()
            completed_stories: list[int] = [0]

            def process_story(si: int, story: dict) -> tuple[int, list]:
                name = story["story_name"]
                text = story["text"]
                self._log(f"  [{name}] {len(text):,} chars – extracting …")

                def cb(done, tot, msg):
                    # progress = fraction of this story done, mapped into overall slice
                    with lock:
                        n_done = completed_stories[0]
                    pct = (n_done + done / tot) / max(total_stories, 1)
                    self._update_progress(pct, msg)

                qs = ai_extractor.extract_questions_from_text(
                    text, progress_callback=cb, max_workers=chunk_workers,
                    english_only=eng_only)

                with lock:
                    completed_stories[0] += 1

                self._log(f"  ✓ {len(qs)} question(s) from {name}")
                return si, qs

            with ThreadPoolExecutor(max_workers=min(story_workers, max(total_stories, 1))) as pool:
                futures = {
                    pool.submit(process_story, si, story): si
                    for si, story in valid
                }
                for future in as_completed(futures):
                    si, qs = future.result()
                    story_results[si] = qs

            # Merge in original story order
            all_questions: list[dict] = []
            for si, _ in valid:
                all_questions.extend(story_results.get(si, []))

            self._log(f"\nTotal extracted: {len(all_questions)} question(s)")

            if all_questions:
                saved = db_handler.save_questions(all_questions)
                self._log(f"✅ Saved {saved} question(s) to MySQL database.")
            else:
                self._log("⚠️  No questions were extracted.")

            self._update_progress(1.0, "Done!")
        except FileNotFoundError as e:
            self._log(f"❌ File Error: {e}")
            self._update_progress(0, "Failed")
        except ValueError as e:
            self._log(f"❌ Invalid File: {e}")
            self._update_progress(0, "Failed")
        except RuntimeError as e:
            self._log(f"❌ Processing Error: {e}")
            self._update_progress(0, "Failed")
        except Exception as e:
            self._log(f"❌ Unexpected Error: {e}")
            import traceback
            self._log(f"Details: {traceback.format_exc()}")
            self._update_progress(0, "Failed")
        finally:
            self._running = False
            self.after(0, lambda: self._extract_btn.configure(
                state="normal", text="Extract & Save"))

    def _log(self, msg: str):
        def _do():
            self._log_box.configure(state="normal")
            self._log_box.insert("end", msg + "\n")
            self._log_box.see("end")
            self._log_box.configure(state="disabled")
        self.after(0, _do)

    def _update_progress(self, ratio: float, msg: str):
        def _do():
            self._progress_bar.set(ratio)
            self._progress_label.configure(text=msg)
        self.after(0, _do)

    # ────────────────────────────────────────────────────────────────────────
    #  Questions Tab
    # ────────────────────────────────────────────────────────────────────────
    def _build_questions_tab(self):
        f = ctk.CTkFrame(self._content, fg_color=C_BG)
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        self._frames["questions"] = f

        _header(f, "Question Bank", "Browse, search, and highlight duplicate/similar questions", row=0)

        # ── Toolbar ─────────────────────────────────────────────────────────
        toolbar = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=12)
        toolbar.grid(row=1, column=0, padx=32, pady=(0, 12), sticky="ew")
        toolbar.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(toolbar, text="🔍", font=("Segoe UI", 14)).grid(
            row=0, column=0, padx=(14, 4), pady=10)
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._filter_table())
        ctk.CTkEntry(
            toolbar, textvariable=self._search_var,
            placeholder_text="Search questions …",
            width=260, height=34, font=("Segoe UI", 12),
        ).grid(row=0, column=1, padx=(0, 16), pady=10, sticky="w")

        # Duplicate detection buttons
        dup_frame = ctk.CTkFrame(toolbar, fg_color="transparent")
        dup_frame.grid(row=0, column=3, padx=10, pady=8, sticky="e")

        # Show duplicates filter
        ctk.CTkCheckBox(
            dup_frame, text="Show Duplicates", variable=self._show_duplicates_var,
            font=("Segoe UI", 12), command=self._filter_table,
            checkbox_width=18, checkbox_height=18
        ).pack(side="left", padx=(0, 16))

        ctk.CTkLabel(dup_frame, text="Find Duplicates:",
                     font=("Segoe UI", 12), text_color=C_MUTED).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            dup_frame, text="🔤 Text Match", width=130, height=32,
            font=("Segoe UI", 12, "bold"),
            fg_color=C_WARN, hover_color="#d97706", text_color="#000",
            command=self._find_text_duplicates,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            dup_frame, text="🤖 AI Mode", width=110, height=32,
            font=("Segoe UI", 12, "bold"),
            fg_color=C_ACCENT2, hover_color="#6d28d9",
            command=self._find_ai_duplicates,
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            dup_frame, text="✕ Clear", width=80, height=32,
            font=("Segoe UI", 12),
            fg_color="#374151", hover_color="#4b5563",
            command=self._clear_highlights,
        ).pack(side="left", padx=4)

        # Refresh
        ctk.CTkButton(
            toolbar, text="↻ Refresh", width=90, height=32,
            font=("Segoe UI", 12),
            fg_color="#1e293b", hover_color="#334155",
            command=self._load_questions,
        ).grid(row=0, column=4, padx=(4, 14), pady=10)

        # ── Legend strip ────────────────────────────────────────────────────
        self._legend_frame = ctk.CTkFrame(f, fg_color="transparent")
        self._legend_frame.grid(row=2, column=0, padx=32, sticky="ew")
        # (populated dynamically)

        # ── Table ───────────────────────────────────────────────────────────
        table_outer = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=12)
        table_outer.grid(row=3, column=0, padx=32, pady=(4, 24), sticky="nsew")
        f.grid_rowconfigure(3, weight=1)
        table_outer.grid_columnconfigure(0, weight=1)
        table_outer.grid_rowconfigure(1, weight=1)

        # Column headers
        headers = ["ID", "No.", "Question", "Option A", "Option B", "Option C", "Option D"]
        col_widths = [50, 60, 320, 140, 140, 140, 140]
        header_frame = ctk.CTkFrame(table_outer, fg_color="#1a2235", corner_radius=0)
        header_frame.grid(row=0, column=0, sticky="ew", padx=0, pady=0)
        for ci, (h, w) in enumerate(zip(headers, col_widths)):
            ctk.CTkLabel(
                header_frame, text=h, width=w, anchor="w",
                font=("Segoe UI", 11, "bold"), text_color=C_MUTED,
            ).grid(row=0, column=ci, padx=(8, 0), pady=8, sticky="w")

        # Scrollable body
        self._table_scroll = ctk.CTkScrollableFrame(
            table_outer, fg_color="transparent", corner_radius=0)
        self._table_scroll.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)
        self._table_scroll.grid_columnconfigure(0, weight=1)

        self._col_widths = col_widths
        self._row_widgets: list[list[ctk.CTkLabel]] = []

        # Status bar
        self._q_status = ctk.CTkLabel(
            table_outer, text="", font=("Segoe UI", 11), text_color=C_MUTED)
        self._q_status.grid(row=2, column=0, sticky="w", padx=16, pady=6)

    def _load_questions(self):
        try:
            self._all_questions = db_handler.fetch_all_questions()
            self._questions = self._all_questions
        except Exception as e:
            messagebox.showerror("DB Error", str(e))
            self._questions = []
            self._all_questions = []
        self._dup_map = {}
        self._filter_table()
        self._update_legend()

    def _filter_table(self):
        q = self._search_var.get().lower()
        show_dups = self._show_duplicates_var.get()
        
        # 1. Start with all cached questions
        filtered = self._all_questions

        # 2. Filter out duplicates if unchecked
        if not show_dups:
            seen_signatures = set()
            new_filtered = []
            for item in filtered:
                # signature based on question text and options
                sig = f"{item.get('question','')}|{item.get('option_a','')}|{item.get('option_b','')}".lower().strip()
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    new_filtered.append(item)
            filtered = new_filtered

        # 3. Apply search query
        if q:
            filtered = [
                row for row in filtered
                if q in str(row.get("question", "")).lower()
                or q in str(row.get("option_a", "")).lower()
                or q in str(row.get("question_number", "")).lower()
            ]
            
        self._questions = filtered
        self._render_table(self._questions, highlight_indices=self._dup_map)

    def _render_table(
        self,
        rows: list[dict],
        highlight_indices: dict[int, int] | None = None,
    ):
        # Clear old widgets
        for widget in self._table_scroll.winfo_children():
            widget.destroy()
        self._row_widgets.clear()

        if not rows:
            ctk.CTkLabel(
                self._table_scroll,
                text="No questions found.",
                font=("Segoe UI", 13),
                text_color=C_MUTED,
            ).pack(pady=40)
            self._q_status.configure(text="0 questions")
            return

        self._q_status.configure(text=f"{len(rows)} question(s)")
        keys = ["id", "question_number", "question", "option_a", "option_b", "option_c", "option_d"]

        # Build index → original position for highlight lookup
        # We highlight by matching on the dict object (id)
        id_to_orig: dict[int, int] = {}
        for orig_i, rr in enumerate(self._all_questions):
            id_to_orig[rr.get("id", orig_i)] = orig_i

        for ri, row in enumerate(rows):
            orig_idx = id_to_orig.get(row.get("id", -1), -1)
            group_id = (highlight_indices or {}).get(orig_idx, None)

            bg = C_CARD if ri % 2 == 0 else "#1a2235"
            if group_id is not None:
                bg = DUP_COLOURS[group_id % len(DUP_COLOURS)]

            row_frame = ctk.CTkFrame(
                self._table_scroll,
                fg_color=bg,
                corner_radius=6,
            )
            row_frame.grid(row=ri, column=0, sticky="ew", padx=4, pady=2)

            # Tooltip-like click to highlight partner
            def _on_click(event, oi=orig_idx, gi=group_id):
                self._jump_to_group(oi, gi)

            row_frame.bind("<Button-1>", _on_click)

            cell_widgets = []
            for ci, key in enumerate(keys):
                val = str(row.get(key, ""))
                # Truncate long text
                display = val if len(val) <= 60 else val[:57] + "…"
                lbl = ctk.CTkLabel(
                    row_frame,
                    text=display,
                    width=self._col_widths[ci],
                    anchor="w",
                    font=("Segoe UI", 11),
                    text_color="#0f1117" if group_id is not None else C_TEXT,
                    wraplength=self._col_widths[ci] - 10,
                )
                lbl.grid(row=0, column=ci, padx=(8, 0), pady=6, sticky="w")
                lbl.bind("<Button-1>", _on_click)
                cell_widgets.append(lbl)

            # Similarity badge
            if group_id is not None:
                badge = ctk.CTkLabel(
                    row_frame,
                    text=f"Group {group_id + 1}",
                    font=("Segoe UI", 9, "bold"),
                    fg_color="#00000033",
                    text_color="#fff",
                    corner_radius=4,
                    width=56,
                )
                badge.grid(row=0, column=len(keys), padx=(4, 8), pady=6)
                badge.bind("<Button-1>", _on_click)

            self._row_widgets.append(cell_widgets)

    def _jump_to_group(self, orig_idx: int, group_id):
        """Scroll to first row in the same duplicate group."""
        if group_id is None or not self._dup_map:
            return
        # find all rows in same group
        partners = [i for i, g in self._dup_map.items() if g == group_id and i != orig_idx]
        if partners and self._row_widgets:
            target = min(partners)
            # Scroll scrollable frame – approximate by updating y
            widgets = self._table_scroll.winfo_children()
            if target < len(widgets):
                widgets[target].focus_set()  # crude scroll-to

    def _find_text_duplicates(self):
        if not self._questions:
            messagebox.showinfo("No Questions", "Load questions first.")
            return
        threshold = float(os.getenv("SIMILARITY_THRESHOLD", "75")) / 100.0
        raw = ai_extractor.find_text_duplicates(self._questions, threshold=threshold)
        # raw: {index: [index,...]} → flatten to {index: group_id}
        assigned: dict[int, int] = {}
        gid = 0
        for i, partners in raw.items():
            if i not in assigned:
                assigned[i] = gid
                for p in partners:
                    assigned[p] = gid
                gid += 1
        self._dup_map = assigned
        count = len(set(assigned.values()))

        # ── auto-log pairs to DB ──────────────────────────────────────────
        self._log_dup_map_to_db(assigned)

        if count == 0:
            messagebox.showinfo("No Duplicates", "No similar questions found above the threshold.")
        else:
            messagebox.showinfo("Duplicates Found", f"Found {len(assigned)} questions in {count} similar group(s).")
        self._render_table(self._questions, highlight_indices=self._dup_map)
        self._update_legend()

    def _find_ai_duplicates(self):
        if not self._questions:
            messagebox.showinfo("No Questions", "Load questions first.")
            return
        self._q_status.configure(text="⏳ Running AI duplicate detection …")
        self.update_idletasks()
        threading.Thread(target=self._run_ai_duplicates, daemon=True).start()

    def _run_ai_duplicates(self):
        try:
            result = ai_extractor.find_ai_duplicates(self._questions)
            self._dup_map = result
            count = len(set(result.values())) if result else 0

            def _done():
                if count == 0:
                    messagebox.showinfo("No Duplicates", "AI found no similar question groups.")
                else:
                    # auto-log AI-found pairs
                    self._log_dup_map_to_db(result)
                    messagebox.showinfo("AI Done", f"AI found {len(result)} questions across {count} similar group(s). Logged to DB.")
                self._render_table(self._questions, highlight_indices=self._dup_map)
                self._update_legend()

            self.after(0, _done)
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("AI Error", str(e)))

    def _clear_highlights(self):
        self._dup_map = {}
        self._render_table(self._questions)
        self._update_legend()

    def _update_legend(self):
        for w in self._legend_frame.winfo_children():
            w.destroy()
        if not self._dup_map:
            return
        groups = sorted(set(self._dup_map.values()))
        ctk.CTkLabel(
            self._legend_frame, text="Legend: ",
            font=("Segoe UI", 11, "bold"), text_color=C_MUTED,
        ).pack(side="left", pady=(0, 8))
        for g in groups:
            col = DUP_COLOURS[g % len(DUP_COLOURS)]
            ctk.CTkLabel(
                self._legend_frame,
                text=f"  Group {g + 1}  ",
                font=("Segoe UI", 10, "bold"),
                fg_color=col,
                text_color="#0f1117",
                corner_radius=6,
            ).pack(side="left", padx=4, pady=(0, 8))

    def _log_dup_map_to_db(self, dup_map: dict[int, int]):
        """
        Convert the internal dup_map (question-list-index → group_id) into
        (original, duplicate) pairs keyed by the *smaller* index in each group,
        then persist to duplicate_questions_log.
        """
        if not dup_map or not self._questions:
            return
        # group_id → [question indices]
        groups: dict[int, list[int]] = {}
        for qi, gid in dup_map.items():
            groups.setdefault(gid, []).append(qi)

        pairs: list[tuple[dict, dict]] = []
        for gid, indices in groups.items():
            if len(indices) < 2:
                continue
            indices_sorted = sorted(indices)
            original = self._questions[indices_sorted[0]]
            for dup_idx in indices_sorted[1:]:
                pairs.append((original, self._questions[dup_idx]))

        try:
            logged = db_handler.log_duplicate_pairs(pairs)
            print(f"[DB] Logged {logged} duplicate pair(s) to duplicate_questions_log")
        except Exception as e:
            print(f"[DB] log_duplicate_pairs error: {e}")

    # ────────────────────────────────────────────────────────────────────────
    #  Duplicate Log Tab
    # ────────────────────────────────────────────────────────────────────────
    def _build_duplog_tab(self):
        f = ctk.CTkFrame(self._content, fg_color=C_BG)
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        self._frames["duplog"] = f

        _header(f, "Duplicate Log", "All flagged duplicate question pairs stored in duplicate_questions_log", row=0)

        # Toolbar
        tb = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=12)
        tb.grid(row=1, column=0, padx=32, pady=(0, 10), sticky="ew")

        ctk.CTkButton(
            tb, text="↻ Refresh", width=100, height=32,
            font=("Segoe UI", 12), fg_color="#1e293b", hover_color="#334155",
            command=self._load_duplog,
        ).pack(side="left", padx=10, pady=8)

        ctk.CTkButton(
            tb, text="🗑️ Clear Log", width=110, height=32,
            font=("Segoe UI", 12), fg_color=C_DANGER, hover_color="#dc2626",
            command=self._clear_duplog,
        ).pack(side="left", padx=4, pady=8)

        self._duplog_status = ctk.CTkLabel(
            tb, text="", font=("Segoe UI", 11), text_color=C_MUTED)
        self._duplog_status.pack(side="left", padx=16)

        # Table
        outer = ctk.CTkFrame(f, fg_color=C_CARD, corner_radius=12)
        outer.grid(row=2, column=0, padx=32, pady=(0, 24), sticky="nsew")
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(1, weight=1)

        # Header row
        dl_headers  = ["Log ID", "Orig ID", "Dup ID", "Original Question", "Duplicate Question", "Status", "Logged At"]
        dl_widths   = [60, 60, 60, 240, 240, 90, 130]
        hdr = ctk.CTkFrame(outer, fg_color="#1a2235", corner_radius=0)
        hdr.grid(row=0, column=0, sticky="ew")
        for ci, (h, w) in enumerate(zip(dl_headers, dl_widths)):
            ctk.CTkLabel(
                hdr, text=h, width=w, anchor="w",
                font=("Segoe UI", 11, "bold"), text_color=C_MUTED,
            ).grid(row=0, column=ci, padx=(8, 0), pady=8, sticky="w")

        self._duplog_scroll = ctk.CTkScrollableFrame(outer, fg_color="transparent", corner_radius=0)
        self._duplog_scroll.grid(row=1, column=0, sticky="nsew")
        self._duplog_scroll.grid_columnconfigure(0, weight=1)
        self._duplog_col_widths = dl_widths

    def _load_duplog(self):
        rows = db_handler.fetch_duplicate_log()
        for w in self._duplog_scroll.winfo_children():
            w.destroy()

        self._duplog_status.configure(text=f"{len(rows)} log entry(ies)")

        if not rows:
            ctk.CTkLabel(
                self._duplog_scroll,
                text="No duplicate pairs logged yet. Run 'Find Duplicates' first.",
                font=("Segoe UI", 13), text_color=C_MUTED,
            ).pack(pady=40)
            return

        for ri, row in enumerate(rows):
            is_deleted = row.get("deleted_at") is not None
            bg = "#1a2235" if ri % 2 == 0 else C_CARD
            if is_deleted:
                bg = "#1f1a1a"  # dark red tint for deleted rows

            rf = ctk.CTkFrame(self._duplog_scroll, fg_color=bg, corner_radius=6)
            rf.grid(row=ri, column=0, sticky="ew", padx=4, pady=2)

            cells = [
                str(row.get("id", "")),
                str(row.get("original_id", "")),
                str(row.get("duplicate_id", "")),
                str(row.get("original_question",  ""))[:80],
                str(row.get("duplicate_question", ""))[:80],
                "🗑 Deleted" if is_deleted else "✓ Active",
                str(row.get("created_at", ""))[:16],
            ]
            for ci, (val, w) in enumerate(zip(cells, self._duplog_col_widths)):
                colour = C_DANGER if (ci == 5 and is_deleted) else (C_SUCCESS if ci == 5 else C_TEXT)
                ctk.CTkLabel(
                    rf, text=val, width=w, anchor="w",
                    font=("Segoe UI", 11), text_color=colour,
                    wraplength=w - 10,
                ).grid(row=0, column=ci, padx=(8, 0), pady=6, sticky="w")

    def _clear_duplog(self):
        if not messagebox.askyesno("Clear Log", "Delete ALL rows from duplicate_questions_log?"):
            return
        db_handler.clear_duplicate_log()
        self._load_duplog()

    # ────────────────────────────────────────────────────────────────────────
    #  Settings Tab
    # ────────────────────────────────────────────────────────────────────────
    def _build_settings_tab(self):
        f = ctk.CTkFrame(self._content, fg_color=C_BG)
        f.grid_columnconfigure(0, weight=1)
        self._frames["settings"] = f

        _header(f, "Settings", "Configure database, API key, and detection options", row=0)

        # ── Scrollable settings body ─────────────────────────────────────────
        scroll = ctk.CTkScrollableFrame(f, fg_color="transparent")
        scroll.grid(row=1, column=0, padx=32, pady=8, sticky="nsew")
        f.grid_rowconfigure(1, weight=1)
        scroll.grid_columnconfigure(0, weight=1)

        # DB card
        db_card = _settings_card(scroll, "🗄️  Database (MySQL)", row=0)
        self._s_db_host = _settings_field(db_card, "Host",     os.getenv("DB_HOST", "localhost"), row=0)
        self._s_db_user = _settings_field(db_card, "User",     os.getenv("DB_USER", "root"),      row=1)
        self._s_db_pass = _settings_field(db_card, "Password", os.getenv("DB_PASSWORD", ""),      row=2, show="*")
        self._s_db_name = _settings_field(db_card, "Database", os.getenv("DB_NAME", "questionsdb"), row=3)

        test_btn = ctk.CTkButton(
            db_card, text="Test Connection", width=160, height=36,
            font=("Segoe UI", 12, "bold"),
            fg_color=C_ACCENT, hover_color="#3a75e8",
            command=self._test_connection,
        )
        test_btn.grid(row=4, column=0, columnspan=2, padx=16, pady=(12, 16), sticky="w")

        self._db_test_label = ctk.CTkLabel(db_card, text="", font=("Segoe UI", 12))
        self._db_test_label.grid(row=4, column=2, padx=16, pady=(12, 16), sticky="w")

        # API card
        api_card = _settings_card(scroll, "🔑  Mistral API Key", row=1)
        self._s_api_key = _settings_field(
            api_card, "API Key", os.getenv("MISTRAL_API_KEY", ""), row=0, show="*")

        # Duplicate detection card
        dup_card = _settings_card(scroll, "🔍  Duplicate Detection", row=2)
        ctk.CTkLabel(
            dup_card, text="Text-Match Similarity Threshold",
            font=("Segoe UI", 12), text_color=C_TEXT,
        ).grid(row=0, column=0, padx=16, pady=(16, 4), sticky="w")

        self._threshold_val = ctk.IntVar(value=int(os.getenv("SIMILARITY_THRESHOLD", "75")))
        self._threshold_lbl = ctk.CTkLabel(
            dup_card,
            text=f"{self._threshold_val.get()}%",
            font=("Segoe UI", 13, "bold"),
            text_color=C_ACCENT,
        )
        self._threshold_lbl.grid(row=0, column=1, padx=16, pady=(16, 4), sticky="e")

        slider = ctk.CTkSlider(
            dup_card,
            from_=50, to=95, number_of_steps=45,
            variable=self._threshold_val,
            width=300,
            command=lambda v: self._threshold_lbl.configure(text=f"{int(v)}%"),
        )
        slider.grid(row=1, column=0, columnspan=2, padx=16, pady=(0, 20), sticky="w")

        ctk.CTkLabel(
            dup_card,
            text="Higher threshold = stricter matching (fewer false positives)",
            font=("Segoe UI", 11), text_color=C_MUTED,
        ).grid(row=2, column=0, columnspan=2, padx=16, pady=(0, 16), sticky="w")

        # Performance card
        perf_card = _settings_card(scroll, "⚡  Parallel Processing", row=3)
        ctk.CTkLabel(
            perf_card,
            text="Higher values = faster extraction but more API pressure.",
            font=("Segoe UI", 11), text_color=C_MUTED,
        ).grid(row=1, column=0, columnspan=2, padx=16, pady=(0, 4), sticky="w")
        self._s_chunk_workers = _settings_field(
            perf_card, "Chunk Workers", os.getenv("CHUNK_WORKERS", "4"), row=1)
        self._s_story_workers = _settings_field(
            perf_card, "Story Workers", os.getenv("STORY_WORKERS", "3"), row=2)
        ctk.CTkLabel(
            perf_card,
            text="Chunk Workers: parallel Mistral calls per story (recommended 3–5)\n"
                 "Story Workers: parallel stories processed at once (recommended 2–4)",
            font=("Segoe UI", 10), text_color=C_MUTED, justify="left",
        ).grid(row=4, column=0, columnspan=2, padx=16, pady=(0, 16), sticky="w")

        # Save button
        ctk.CTkButton(
            scroll, text="💾  Save Settings", height=44, width=200,
            font=("Segoe UI", 14, "bold"),
            fg_color=C_SUCCESS, hover_color="#16a34a",
            command=self._save_settings,
        ).grid(row=4, column=0, pady=(24, 8), sticky="w")

    def _test_connection(self):
        # Temporarily apply entered values
        os.environ["DB_HOST"]     = self._s_db_host.get()
        os.environ["DB_USER"]     = self._s_db_user.get()
        os.environ["DB_PASSWORD"] = self._s_db_pass.get()
        os.environ["DB_NAME"]     = self._s_db_name.get()
        ok, msg = db_handler.test_connection()
        colour  = C_SUCCESS if ok else C_DANGER
        self._db_test_label.configure(text=("✓ " if ok else "✗ ") + msg, text_color=colour)

    def _save_settings(self):
        pairs = {
            "DB_HOST":              self._s_db_host.get(),
            "DB_USER":              self._s_db_user.get(),
            "DB_PASSWORD":          self._s_db_pass.get(),
            "DB_NAME":              self._s_db_name.get(),
            "MISTRAL_API_KEY":      self._s_api_key.get(),
            "SIMILARITY_THRESHOLD": str(self._threshold_val.get()),
            "CHUNK_WORKERS":        self._s_chunk_workers.get(),
            "STORY_WORKERS":        self._s_story_workers.get(),
        }
        for key, val in pairs.items():
            set_key(ENV_PATH, key, val)
            os.environ[key] = val
        messagebox.showinfo("Saved", "Settings saved to .env successfully!")


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  Utility helpers                                                        ║
# ╚══════════════════════════════════════════════════════════════════════════╝

def _header(parent, title: str, subtitle: str, row: int):
    f = ctk.CTkFrame(parent, fg_color="transparent")
    f.grid(row=row, column=0, padx=32, pady=(28, 16), sticky="ew")
    ctk.CTkLabel(f, text=title, font=("Segoe UI", 24, "bold"),
                 text_color=C_TEXT).pack(anchor="w")
    ctk.CTkLabel(f, text=subtitle, font=("Segoe UI", 13),
                 text_color=C_MUTED).pack(anchor="w", pady=(2, 0))


def _settings_card(parent, title: str, row: int) -> ctk.CTkFrame:
    """Return a styled card frame placed at *row* inside *parent*."""
    card = ctk.CTkFrame(parent, fg_color=C_CARD, corner_radius=12)
    card.grid(row=row, column=0, pady=(0, 16), sticky="ew")
    card.grid_columnconfigure(1, weight=1)
    ctk.CTkLabel(card, text=title, font=("Segoe UI", 13, "bold"),
                 text_color=C_ACCENT).grid(
        row=0, column=0, columnspan=3, padx=16, pady=(14, 4), sticky="w")
    return card


def _settings_field(
    parent: ctk.CTkFrame,
    label: str,
    value: str,
    row: int,
    show: str = "",
) -> ctk.CTkEntry:
    """Add a labelled entry to *parent*, return the Entry widget."""
    ctk.CTkLabel(parent, text=label, font=("Segoe UI", 12),
                 text_color=C_MUTED, width=110, anchor="w").grid(
        row=row + 1, column=0, padx=(16, 8), pady=6, sticky="w")
    entry = ctk.CTkEntry(
        parent, width=340, height=34, font=("Segoe UI", 12), show=show)
    entry.insert(0, value)
    entry.grid(row=row + 1, column=1, padx=(0, 16), pady=6, sticky="w")
    return entry


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  Entry point                                                            ║
# ╚══════════════════════════════════════════════════════════════════════════╝
if __name__ == "__main__":
    app = App()
    app.mainloop()

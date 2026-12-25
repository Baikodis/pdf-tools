"""The «Экспорт в Word» window: pages, mode, progress and the result."""
from __future__ import annotations

import shutil
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from . import jobs
from . import openfile
from . import writer
from .convert import pages_without_text, text_page_ratio
from .dialogs import Dialog, field_menu, show_over, tell
from .theme import theme_for

# Below this share of correctly ordered fragments the document reads as nonsense.
ORDER_THRESHOLD = 0.9


class ExportDialog(Dialog):
    MODES = (
        ("rich", "С форматированием"),
        ("text", "Только текст"),
    )

    def __init__(self, master: tk.Misc, editor) -> None:
        super().__init__(master, "Экспорт в Word")
        self.editor = editor
        self.pdf_path: Path = editor.pdf_path
        self.total: int = editor.pages
        self.job: jobs.ConversionJob | None = None
        self.result_path: str | None = None
        self.preparing = False  # the pictures, before the job can start
        self._folder: str | None = None  # holds the edited copy while converting

        self._build()
        self._toggle_range()
        self._explain_mode()
        show_over(self, master.winfo_toplevel())

    def _build(self) -> None:
        px, body = theme_for(self).px, self.body
        wrap = px(440)

        self.note = ttk.Label(
            body, text=self._describe(), style="Warning.TLabel", wraplength=wrap
        )
        if self.note.cget("text"):
            self.note.pack(anchor="w", pady=(0, px(14)))

        self.all_pages = tk.BooleanVar(self, value=True)
        self.first = tk.StringVar(self, value="1")
        self.last = tk.StringVar(self, value=str(self.total))
        ttk.Radiobutton(
            body, text="Весь документ", variable=self.all_pages, value=True,
            command=self._toggle_range,
        ).pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(px(2), 0))
        ttk.Radiobutton(
            row, text="Страницы с", variable=self.all_pages, value=False,
            command=self._toggle_range,
        ).pack(side="left")
        self.first_entry = ttk.Entry(row, textvariable=self.first, width=5)
        self.first_entry.pack(side="left", padx=px(6))
        ttk.Label(row, text="по").pack(side="left")
        self.last_entry = ttk.Entry(row, textvariable=self.last, width=5)
        self.last_entry.pack(side="left", padx=px(6))
        for entry in (self.first_entry, self.last_entry):
            field_menu(entry)

        self.mode = tk.StringVar(self, value="rich")
        modes = ttk.Frame(body)
        modes.pack(anchor="w", pady=(px(16), 0))
        for value, label in self.MODES:
            ttk.Radiobutton(
                modes, text=label, value=value, variable=self.mode,
                command=self._explain_mode,
            ).pack(side="left", padx=(0, px(14)))
        self.mode_note = ttk.Label(body, style="Muted.TLabel", wraplength=wrap)
        self.mode_note.pack(anchor="w", pady=(px(4), 0))
        self.lost_note = ttk.Label(
            body, style="Warning.TLabel", wraplength=wrap,
            text=f"Вставленных картинок: {len(self.editor.items)}. "
                 "Они не попадут в Word.",
        )

        # Shown once a conversion starts, the buttons once there is a file to open.
        self.outcome = ttk.Frame(body)
        self.progress = ttk.Progressbar(self.outcome, mode="determinate", length=wrap)
        self.progress.pack(fill="x", pady=(px(20), px(8)))
        self.status = ttk.Label(self.outcome, wraplength=wrap)
        self.status.pack(anchor="w")
        self.result_row = ttk.Frame(self.outcome)
        self.open_button = ttk.Button(
            self.result_row, text="Открыть Word", style="Outline.TButton",
            command=self.open_result,
        )
        self.open_button.pack(side="left")
        self.folder_button = ttk.Button(
            self.result_row, text="Показать папку", style="Outline.TButton",
            command=self.show_result_folder,
        )
        self.folder_button.pack(side="left", padx=(px(8), 0))

        self.close_button = self.add_button("Закрыть", self.cancel)
        self.run_button = self.add_button("Сохранить как Word", self.run, primary=True)

    def accept(self) -> None:
        """Enter in a field starts nothing: the file is still to be chosen."""

    # ---- inputs ------------------------------------------------------

    def _explain_mode(self) -> None:
        self.mode_note.configure(text={
            "rich": "Шрифт, размеры, поля, выравнивание, списки, подчёркивания "
                    "и картинки – как в PDF. Текст и его порядок сохраняются.",
            "text": "Голый текст без всякого оформления и без картинок.",
        }[self.mode.get()])
        if self.mode.get() == "text" and self.editor.items:
            self.lost_note.pack(anchor="w", pady=(theme_for(self).px(8), 0),
                                after=self.mode_note)
        else:
            self.lost_note.pack_forget()

    def _toggle_range(self) -> None:
        state = "disabled" if self.all_pages.get() else "normal"
        for widget in (self.first_entry, self.last_entry):
            widget.configure(state=state)

    def _describe(self) -> str:
        if text_page_ratio(self.pdf_path) == 0:
            return ("В файле нет текстового слоя – это скан. В Word приедут "
                    "картинки страниц, а не редактируемый текст.")
        blank = pages_without_text(self.pdf_path)
        if not blank:
            return ""
        listed = ", ".join(str(n) for n in blank[:8])
        if len(blank) > 8:
            listed += f" и ещё {len(blank) - 8}"
        # «Страница без текста: 2» reads as «two pages», so say how many first.
        if len(blank) == 1:
            return (f"Одна страница без текста – № {listed}. "
                    "Пустая в самом PDF либо скан.")
        return (f"Страниц без текста: {len(blank)} – № {listed}. "
                "Пустые в самом PDF либо сканы.")

    def _page_range(self) -> tuple[int, int | None]:
        if self.all_pages.get():
            return 0, None
        try:
            first = int(self.first.get())
            last = int(self.last.get())
        except ValueError as exc:
            raise ValueError("Номера страниц – целые числа") from exc
        if 1 <= last < first <= self.total:
            raise ValueError("Первая страница больше последней")
        if not 1 <= first <= last <= self.total:
            raise ValueError(f"Диапазон должен быть в пределах 1…{self.total}")
        return first - 1, last

    # ---- running -----------------------------------------------------

    def run(self) -> None:
        try:
            self._page_range()
        except ValueError as exc:
            tell(self, "Страницы", str(exc), "error")
            return
        target = filedialog.asksaveasfilename(
            parent=self,
            title="Куда сохранить Word",
            defaultextension=".docx",
            initialfile=self.pdf_path.with_suffix(".docx").name,
            filetypes=[("Документ Word", "*.docx")],
        )
        if target:
            self._convert_into(target)

    def _prepare(self, target: str) -> None:
        """Convert what is on screen now: pages as turned, pictures handed over
        apart."""
        editor, mode = self.editor, self.mode.get()
        turns, pages = dict(editor.turns), self._page_range()
        folder = self._folder = editor.worker.new_folder()

        def start(pictures: Path | None) -> None:
            if not self.preparing:  # the window has been closed
                shutil.rmtree(folder, ignore_errors=True)
                return
            self.preparing = False
            source, task = self.pdf_path, None
            try:
                if any(quarters % 4 for quarters in turns.values()):
                    source = Path(folder) / "document.pdf"
                    task = writer.store(folder, self.pdf_path, source.with_suffix(".part"),
                                        source, turns, None)
                self.job = jobs.ConversionJob(source, target, mode, *pages, pictures, task)
            except Exception as exc:
                self._not_started(exc)
                return
            self.after(120, self._follow)

        def failed(error: Exception) -> None:
            if self.preparing:
                self._not_started(error)

        self.preparing = True
        if editor.items and mode == "rich":
            editor.store_pictures(folder, start, failed)
        else:
            start(None)

    def _convert_into(self, target: str) -> None:
        """Start the converter in its own process and follow it from the main loop."""
        self.run_button.configure(state="disabled")
        self.outcome.pack(fill="x")
        self.result_row.pack_forget()
        self.close_button.configure(text="Отмена")
        self.progress.configure(value=0, maximum=100)
        self.status.configure(text="Идёт конвертация…")
        try:
            self._prepare(target)
        except Exception as exc:
            self._not_started(exc)

    def _not_started(self, error: Exception) -> None:
        self.preparing = False
        self._idle()
        self.status.configure(text="Не запустилось")
        tell(self, "Не получилось", sentence(error), "error")

    def _follow(self) -> None:
        if self.job is None:  # the window was closed mid-conversion
            return
        update = self.job.poll()
        if update.total:
            self.progress.configure(value=update.done / max(update.total, 1) * 100)
            self.status.configure(text=f"Страница {update.done} из {update.total}")
        if not update.finished:
            self.after(120, self._follow)
            return

        target = self.job.out
        self.job = None
        self._idle()
        if not update.ok:
            self.progress.configure(value=0)
            self.status.configure(text="Ошибка")
            tell(self, "Не получилось", sentence(update.error), "error")
            return
        self.progress.configure(value=100)
        self._finish(target, update.kept, update.order)

    def _idle(self) -> None:
        self.run_button.configure(state="normal")
        self.close_button.configure(text="Закрыть")
        self._drop_copy()

    def _drop_copy(self) -> None:
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None

    def destroy(self) -> None:
        """Do not leave the converter running behind a closed window."""
        if self.job is not None:
            self.job.stop()
            self.job = None
        self.preparing = False
        self._drop_copy()
        super().destroy()

    # ---- result ------------------------------------------------------

    def _finish(self, target: str, share: float | None,
                order: float | None = None) -> None:
        """Say plainly how much of the text reached the document, and in what order."""
        self.result_path = target
        self.outcome.pack(fill="x")
        self.result_row.pack(anchor="w", pady=(theme_for(self).px(8), 0))
        percent = None if share is None else round(share * 100)
        complaint = self._complaint(percent, order)
        if complaint:
            self.status.configure(text=f"Готово с оговоркой: {Path(target).name}")
            tell(self, "Готово, но не полностью", f"{complaint}\n\nФайл: {target}",
                 "error")
            return
        self.status.configure(text=f"Готово: {Path(target).name}")

    @staticmethod
    def _complaint(percent: int | None, order: float | None) -> str:
        """What went wrong with the result, if anything.

        Two different failures: text can be dropped, and text can be shuffled.
        The second one is invisible to a count of letters - every word is in the
        file and the document still reads as nonsense.
        """
        if percent is not None and percent < 90:
            return f"В Word попало примерно {percent}% текста этого PDF."
        if order is not None and order < ORDER_THRESHOLD:
            return ("Текст перенесён целиком, но часть кусков встала не в том "
                    "порядке – разметка этого PDF читается неоднозначно.")
        return ""

    def open_result(self) -> None:
        self._hand_over(openfile.open_file)

    def show_result_folder(self) -> None:
        self._hand_over(openfile.show_in_folder)

    def _hand_over(self, action) -> None:
        try:
            action(self.result_path)
        except Exception as exc:
            tell(self, "Не открылось", str(exc), "error")

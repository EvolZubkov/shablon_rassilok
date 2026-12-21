"""Подтверждение закрытия окна, если в конструкторе есть несохранённые изменения.

Qt не знает о состоянии страницы, поэтому при закрытии окна у страницы
спрашивают ``window.hasUnsavedChanges()`` и, если ответ «да», показывают
вопрос. Логика не зависит от Qt и проверяется тестами на заглушках.
"""

from typing import Callable

UNSAVED_JS = 'Boolean(window.hasUnsavedChanges && window.hasUnsavedChanges())'
CONFIRM_TITLE = 'Закрыть Почтелье?'
CONFIRM_TEXT = 'Вы точно хотите выйти? Все несохранённые изменения будут потеряны.'
STAY_LABEL = 'Остаться'
EXIT_LABEL = 'Выйти'

# Если страница не ответила (завис JS), окно всё равно должно закрыться.
JS_ANSWER_TIMEOUT_MS = 1500


class CloseGuard:
    """Решает, закрывать ли окно: спрашивает страницу и при необходимости пользователя."""

    def __init__(self, window, ask_confirmation: Callable[[], bool],
                 schedule: Callable[[int, Callable[[], None]], None]) -> None:
        self._window = window
        self._ask = ask_confirmation
        self._schedule = schedule
        self._confirmed = False
        self._pending = False

    def on_close_event(self, event, view) -> None:
        """Вызывается из ``closeEvent``: принимает закрытие или откладывает его."""
        if self._confirmed or view is None:
            event.accept()
            return
        event.ignore()
        if self._pending:
            return
        self._pending = True
        answered = []

        def on_answer(has_unsaved) -> None:
            if answered:
                return
            answered.append(True)
            self._finish(bool(has_unsaved))

        view.page().runJavaScript(UNSAVED_JS, on_answer)
        self._schedule(JS_ANSWER_TIMEOUT_MS, lambda: on_answer(False))

    def _finish(self, has_unsaved: bool) -> None:
        self._pending = False
        if has_unsaved and not self._ask():
            return
        self._confirmed = True
        self._window.close()


def confirm_exit_dialog(parent) -> bool:
    """Модальный вопрос «Вы точно хотите выйти?». True — пользователь выходит."""
    from PyQt5.QtWidgets import QMessageBox

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(CONFIRM_TITLE)
    box.setText(CONFIRM_TEXT)
    exit_button = box.addButton(EXIT_LABEL, QMessageBox.DestructiveRole)
    stay_button = box.addButton(STAY_LABEL, QMessageBox.RejectRole)
    box.setDefaultButton(stay_button)
    box.setEscapeButton(stay_button)
    box.exec_()
    return box.clickedButton() is exit_button

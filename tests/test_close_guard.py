"""Подтверждение закрытия окна: вопрос только при несохранённых изменениях."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from close_guard import JS_ANSWER_TIMEOUT_MS, UNSAVED_JS, CloseGuard  # noqa: E402


class FakeEvent:
    def __init__(self):
        self.state = None

    def accept(self):
        self.state = 'accepted'

    def ignore(self):
        self.state = 'ignored'


class FakePage:
    def __init__(self):
        self.script = None
        self.callback = None

    def runJavaScript(self, script, callback):
        self.script = script
        self.callback = callback


class FakeView:
    def __init__(self):
        self._page = FakePage()

    def page(self):
        return self._page


class FakeWindow:
    def __init__(self, guard_factory):
        self.close_calls = 0
        self.guard = guard_factory(self)

    def close(self):
        self.close_calls += 1
        # Qt снова вызывает closeEvent
        self.guard.on_close_event(FakeEvent(), None)


def make(answer=True):
    timers = []
    asked = []

    def ask():
        asked.append(True)
        return answer

    window = FakeWindow(lambda w: CloseGuard(w, ask, lambda ms, fn: timers.append((ms, fn))))
    return window, asked, timers


def test_closes_without_question_when_nothing_is_unsaved():
    window, asked, _ = make()
    view, event = FakeView(), FakeEvent()
    window.guard.on_close_event(event, view)
    assert event.state == 'ignored'
    assert view.page().script == UNSAVED_JS
    view.page().callback(False)
    assert asked == []
    assert window.close_calls == 1


def test_asks_and_closes_when_user_confirms():
    window, asked, _ = make(answer=True)
    view = FakeView()
    window.guard.on_close_event(FakeEvent(), view)
    view.page().callback(True)
    assert asked == [True]
    assert window.close_calls == 1


def test_stays_open_when_user_declines():
    window, asked, _ = make(answer=False)
    view = FakeView()
    window.guard.on_close_event(FakeEvent(), view)
    view.page().callback(True)
    assert asked == [True]
    assert window.close_calls == 0


def test_second_attempt_after_decline_asks_again():
    window, asked, _ = make(answer=False)
    view = FakeView()
    window.guard.on_close_event(FakeEvent(), view)
    view.page().callback(True)
    window.guard.on_close_event(FakeEvent(), view)
    view.page().callback(True)
    assert len(asked) == 2


def test_repeated_close_while_waiting_does_not_stack_questions():
    window, asked, _ = make()
    view = FakeView()
    window.guard.on_close_event(FakeEvent(), view)
    event = FakeEvent()
    window.guard.on_close_event(event, view)
    assert event.state == 'ignored'
    view.page().callback(True)
    assert asked == [True]


def test_silent_page_does_not_block_closing():
    window, asked, timers = make()
    window.guard.on_close_event(FakeEvent(), FakeView())
    delay, fire = timers[0]
    assert delay == JS_ANSWER_TIMEOUT_MS
    fire()
    assert asked == []
    assert window.close_calls == 1


def test_late_answer_after_timeout_is_ignored():
    window, asked, timers = make()
    view = FakeView()
    window.guard.on_close_event(FakeEvent(), view)
    timers[0][1]()
    view.page().callback(True)
    assert asked == []
    assert window.close_calls == 1


def test_closes_immediately_without_a_view():
    window, _, _ = make()
    event = FakeEvent()
    window.guard.on_close_event(event, None)
    assert event.state == 'accepted'

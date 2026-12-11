from __future__ import annotations

from datetime import date
from pathlib import Path

from lovia_todos.store import Store, Todo


def test_a_repeat_is_the_same_todo_and_lends_it_a_date(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    first, new = store.note(
        "给王总回电话", session_id="s1", run_id="r1", quote="提醒我给王总回电话"
    )
    assert new and first.by == "assistant" and first.session_id == "s1"
    again, new = store.note("明天给王总回电话。", due=date(2026, 12, 12))
    assert not new and again.id == first.id
    assert again.due == date(2026, 12, 12)
    assert store.note("交季度报告")[1]  # alike in a word, not the same intent
    assert len(store.open()) == 2


def test_a_shorter_wording_repeats_unless_the_days_differ(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    first, _ = store.note("交今年的报销单（财务月底关账）", due=date(2026, 12, 31))
    again, new = store.note("交报销单", due=date(2026, 12, 31))
    assert not new and again.id == first.id
    assert store.note("交报销单", due=date(2027, 1, 31))[1]
    assert store.note("交报告")[1]  # too short to judge by what it holds


def test_a_done_todo_said_again_is_new(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    todo, _ = store.note("Renew my passport")
    store.edit(todo.id, done=True)
    assert store.note("renew my passport")[1]


def test_complete_by_id_by_words_or_asks_which(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    call, _ = store.note("给王总回电话")
    store.note("给李总发邮件")
    store.note("给李总回电话")
    done = store.complete("给王总回电话")
    assert isinstance(done, Todo) and done.id == call.id and done.done_by == "assistant"
    which = store.complete("李总")
    assert isinstance(which, list) and {t.text for t in which} == {"给李总发邮件", "给李总回电话"}
    assert store.complete("买菜") == []
    by_id = store.complete(which[0].id)
    assert isinstance(by_id, Todo) and by_id.done_at is not None


def test_related_names_the_open_todos_sharing_its_words(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    book, _ = store.note("约牙医")
    store.note("给猫买猫粮")
    visit, _ = store.note("去看牙医（周四下午三点）")
    assert store.related(visit) == [book]
    store.edit(book.id, done=True)
    assert store.related(visit) == []


def test_complete_by_a_word_the_todo_holds(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    call, _ = store.note("给房东打电话，说热水器坏了的事")
    store.note("给猫买猫粮")
    done = store.complete("房东")
    assert isinstance(done, Todo) and done.id == call.id


def test_edits_persist_and_undoing_done_clears_it(tmp_path: Path) -> None:
    path = tmp_path / "todos.json"
    store = Store(path)
    todo = store.add("读完《置身事内》")
    assert todo.by == "you"
    store.edit(todo.id, text="读完《置身事内》第三章", due=date(2026, 12, 20), done=True)
    store.edit(todo.id, done=False)
    again = Store(path).get(todo.id)
    assert again is not None
    assert again.text == "读完《置身事内》第三章" and again.due == date(2026, 12, 20)
    assert again.done_at is None and again.done_by is None
    store.edit(todo.id, due=None)
    assert Store(path).get(todo.id).due is None  # type: ignore[union-attr]
    assert store.edit("nope", text="x") is None
    assert store.remove(todo.id) and not store.remove(todo.id)


def test_chats_learn_titles_and_go(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    store.note("a", session_id="s1")
    store.note("b", session_id="s2")
    assert store.unknown_chats() == ["s1", "s2"]
    store.retitle("s1", "预算")
    store.retitle("elsewhere", "not one of ours")
    assert store.chat("elsewhere") is None
    store.chats_gone(["s2"])
    assert store.unknown_chats() == []
    # Events were missed: every title is read again, until an event says it.
    store.doubt_chats()
    assert store.unknown_chats() == ["s1"]
    store.retitle("s1", "预算")
    assert store.unknown_chats() == []
    store.chats_gone(None)
    assert store.chat("s1").gone  # type: ignore[union-attr]
    assert len(store.open()) == 2  # the to-dos stay


def test_a_removed_todo_comes_back_as_it_was(tmp_path: Path) -> None:
    store = Store(tmp_path / "todos.json")
    todo, _ = store.note("给王总回电话", session_id="s1", quote="提醒我给王总回电话")
    store.remove(todo.id)
    assert store.restore(todo) == todo
    assert store.restore(todo) is store.get(todo.id)  # twice is once
    assert len(store.todos) == 1

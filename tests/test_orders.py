from pathlib import Path

import pytest

from agent_panel.orders import Order, OrderError, build_prompt, check_refs, parse_order, thread_summary_en
from agent_panel.store import Store


def test_mention_first_word():
    assert parse_order("@claude почини колесо") == Order("claude", (), "почини колесо")
    assert parse_order("  @Claude, почини").agent == "claude"
    assert parse_order("@claude\nпочини") == Order("claude", (), "почини")


def test_antigravity_alias():
    assert parse_order("@antigravity сделай").agent == "agy"
    assert parse_order("@agy сделай") == Order("agy", (), "сделай")


def test_mention_not_first_is_note():
    o = parse_order("письмо a@claude.ai и @claude потом")
    assert o.agent is None and o.body == "письмо a@claude.ai и @claude потом"


def test_unknown_agent_raises():
    with pytest.raises(OrderError, match=r"^Unknown agent @codex\. Use @claude or @agy\.$"):
        parse_order("@codex сделай")


def test_refs_found_outside_code():
    o = parse_order("@claude смотри #12 и #7, а ещё #12")
    assert o.refs == (12, 7) and o.body == "смотри #12 и #7, а ещё #12"
    assert parse_order("код `#12` тут").refs == ()
    assert parse_order("```\nx = 1  #12\n```").refs == ()
    assert parse_order("пишу на C# и a#3").refs == ()
    assert parse_order("(#5)").refs == (5,)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "p.db")


def test_check_refs_missing_and_foreign_chat(store):
    a = store.add_chat(store.add_project("a", Path("E:/A")).id, "General")
    b = store.add_chat(store.add_project("b", Path("E:/B")).id, "General")
    mine = store.add_thread(a.id, "t", "claude")
    other = store.add_thread(b.id, "t", "claude")
    check_refs(parse_order(f"#{mine.id}"), store, a.id)  # no error
    with pytest.raises(OrderError, match=r"^Thread #999 not found$"):
        check_refs(parse_order("#999"), store, a.id)
    with pytest.raises(OrderError, match=f"^Thread #{other.id} not found$"):
        check_refs(parse_order(f"#{other.id}"), store, a.id)
    gone = store.add_thread(a.id, "x", "agy")
    store.delete_thread(gone.id)
    with pytest.raises(OrderError, match=f"^Thread #{gone.id} not found$"):
        check_refs(parse_order(f"#{gone.id}"), store, a.id)


def test_thread_summary_is_last_agent_reply(store):
    t = store.add_thread(store.add_chat(store.add_project("a", Path("E:/A")).id, "General").id, "t", "claude")
    assert thread_summary_en(store, t.id) == ""
    store.add_message(t.id, "agent", text_en="first")
    store.add_message(t.id, "agent", text_en="x" * 3000)
    store.add_message(t.id, "tool", text_en="Bash: ls")
    assert thread_summary_en(store, t.id) == "x" * 2000
    assert thread_summary_en(store, t.id, limit=5) == "xxxxx"


def test_build_prompt_sections():
    got = build_prompt("Fix the wheel", "Goals: ship", [(12, "Claude Code", "Wheel is in Car.cpp"),
                                                         (3, "Antigravity", "Done")])
    assert got == ("Project brief:\nGoals: ship\n\n"
                   "Context from thread #12 (Claude Code):\nWheel is in Car.cpp\n\n"
                   "Context from thread #3 (Antigravity):\nDone\n\n"
                   "Task:\nFix the wheel")
    assert build_prompt("Fix", None, [(4, "Antigravity", "ok")]) == "Context from thread #4 (Antigravity):\nok\n\nTask:\nFix"


def test_build_prompt_plain_body():
    assert build_prompt("Fix the wheel", None, []) == "Fix the wheel"
    assert build_prompt("Fix the wheel", "", []) == "Fix the wheel"


def test_order_without_text_raises():
    for text in ("@claude", "  @claude,  ", "@agy\n"):
        with pytest.raises(OrderError, match=r"^Write the order after @(claude|agy)\.$"):
            parse_order(text)

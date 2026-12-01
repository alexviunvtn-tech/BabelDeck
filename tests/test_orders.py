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


def test_check_refs_missing_and_deleted(store):
    a = store.add_chat(store.add_project("a", Path("E:/A")).id, "General")
    mine = store.add_thread(a.id, "t", "claude")
    check_refs(parse_order(f"#{mine.id}"), store, a.project_id)  # no error
    with pytest.raises(OrderError, match=r"^Thread #999 not found$"):
        check_refs(parse_order("#999"), store, a.project_id)
    gone = store.add_thread(a.id, "x", "agy")
    store.delete_thread(gone.id)
    with pytest.raises(OrderError, match=f"^Thread #{gone.id} not found$"):
        check_refs(parse_order(f"#{gone.id}"), store, a.project_id)


def test_ref_to_other_chat_same_project_ok(store):
    p = store.add_project("p", Path("E:/P"))
    phase, design = store.add_chat(p.id, "Phase 1"), store.add_chat(p.id, "Design doc")  # chat ids differ from p.id
    doc = store.add_thread(design.id, "doc", "claude")
    store.add_thread(phase.id, "impl", "claude")
    check_refs(parse_order(f"@agy проверь #{doc.id}"), store, p.id)  # no error: same project, other chat


def test_ref_to_other_project_rejected(store):
    a, b = store.add_project("a", Path("E:/A")), store.add_project("b", Path("E:/B"))
    store.add_thread(store.add_chat(a.id, "General").id, "t", "claude")
    other = store.add_thread(store.add_chat(b.id, "General").id, "t", "claude")
    with pytest.raises(OrderError, match=f"^Thread #{other.id} not found$"):
        check_refs(parse_order(f"#{other.id}"), store, a.id)


def test_thread_summary_is_last_agent_reply(store):
    t = store.add_thread(store.add_chat(store.add_project("a", Path("E:/A")).id, "General").id, "t", "claude")
    assert thread_summary_en(store, t.id) == ""
    store.add_message(t.id, "agent", text_en="first")
    store.add_message(t.id, "agent", text_en="x" * 3000)
    store.add_message(t.id, "tool", text_en="Bash: ls")
    assert thread_summary_en(store, t.id) == "x" * 2000
    assert thread_summary_en(store, t.id, limit=5) == "xxxxx"


def test_prompt_all_sections_exact_text():
    got = build_prompt("Fix the wheel", "Goals: ship", ("Phase 1", "Gearbox first"),
                       [(12, "Claude Code", "Wheel is in Car.cpp"), (3, "Antigravity", "Done")],
                       [".babeldeck/attachments/20261201-110512_wheel.png", "Source/Vehicle/WheelMesh.as"])
    assert got == ("Project brief:\nGoals: ship\n\n"
                   "Chat brief (Phase 1):\nGearbox first\n\n"
                   "Context from thread #12 (Claude Code):\nWheel is in Car.cpp\n\n"
                   "Context from thread #3 (Antigravity):\nDone\n\n"
                   "Task:\nFix the wheel\n\n"
                   "Attached files:\n"
                   "- `.babeldeck/attachments/20261201-110512_wheel.png`\n"
                   "- `Source/Vehicle/WheelMesh.as`")
    assert build_prompt("Fix", None, None, [(4, "Antigravity", "ok")]) == ("Context from thread #4 (Antigravity):\nok"
                                                                          "\n\nTask:\nFix")
    assert build_prompt("Fix", None, ("Phase 1", "Do it"), []) == "Chat brief (Phase 1):\nDo it\n\nTask:\nFix"


def test_prompt_only_files():
    assert build_prompt("Look", None, None, [], ["a.png"]) == "Task:\nLook\n\nAttached files:\n- `a.png`"
    assert build_prompt("Look", "", ("General", ""), [], ["a.png"]) == "Task:\nLook\n\nAttached files:\n- `a.png`"


def test_prompt_plain_body_unchanged():
    assert build_prompt("Fix the wheel", None, None, []) == "Fix the wheel"
    assert build_prompt("Fix the wheel", "", ("General", "  "), [], ()) == "Fix the wheel"


def test_order_without_text_raises():
    for text in ("@claude", "  @claude,  ", "@agy\n"):
        with pytest.raises(OrderError, match=r"^Write the order after @(claude|agy)\.$"):
            parse_order(text)

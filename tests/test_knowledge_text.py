from mgx.study.knowledge_text import mention_numbers, render_text


def test_mentions_cover_lists_ranges_and_ignore_bare_hashes():
    assert mention_numbers("人物#5、#6、#7常在") == [5, 6, 7]
    assert mention_numbers("人物#4、#5、#6、#7 合计") == [4, 5, 6, 7]
    assert mention_numbers("人物#20 至 #22也在") == [20, 21, 22]
    assert mention_numbers("人物#19至#21等") == [19, 20, 21]
    assert mention_numbers("人物#8至#6") == [8, 6]
    assert mention_numbers("见、#6吧") == []
    assert mention_numbers("人物#2常在周末出门") == [2]


def test_replacement_names_shorthand_and_unnamed_people():
    assert render_text("人物#4、#5、#6常一起吃火锅", {4: "妈妈"}) == (
        "妈妈、某位常出现的人（甲）、某位常出现的人（乙）常一起吃火锅"
    )
    assert render_text("人物#2常在周末出门", {}) == "某位常出现的人常在周末出门"
    assert render_text("人物#4和人物#4都在", {4: "妈妈"}) == "妈妈和妈妈都在"
    assert render_text("人物#5和人物#5都在", {}) == "某位常出现的人和某位常出现的人都在"
    assert render_text("人物#20 至 #22也在", {}) == (
        "某位常出现的人（甲）、某位常出现的人（乙）、某位常出现的人（丙）也在"
    )
    assert render_text("与人物#1（伴侣/情侣）同行", {1: "小李"}) == "与小李（伴侣/情侣）同行"
    assert render_text("人物#4常去公园。人物#5也去。", {4: "妈妈"}) == "妈妈常去公园。某位常出现的人也去。"
    assert render_text("人物#4常去公园。人物#5也去。", {}) == (
        "某位常出现的人（甲）常去公园。某位常出现的人（乙）也去。"
    )
    assert render_text("没有人", {4: "妈妈"}) == "没有人"
    long = render_text("人物#1至#11", {})
    assert "（甲）" in long and "（癸）" in long and "（11）" in long
    assert "（10）" not in long

import mgx.baseline.info_prompts as info_prompts
from mgx.baseline.composite_context_prompts import (
    COMPOSITE_CONTEXT_PROMPT_EN,
    COMPOSITE_CONTEXT_PROMPT_ZH,
    get_composite_context_prompt,
)
from mgx.baseline.info_prompts import EXTRACT_OBJECTS_PROMPT
from mgx.baseline.merge_prompts import (
    COMPOSITE_CONTEXTS_MERGE_PROMPT_EN,
    COMPOSITE_CONTEXTS_MERGE_PROMPT_ZH,
    get_composite_contexts_merge_prompt,
)
from mgx.baseline.semantic_knowledge_prompts import get_semantic_knowledge_prompt


def test_prompts_keep_chinese_task_text():
    assert "仔细分析这张图片" in EXTRACT_OBJECTS_PROMPT
    composite = get_composite_context_prompt([{"memory_id": "1", "caption": "合影"}])
    assert "1" in composite and "合影" in composite
    knowledge = get_semantic_knowledge_prompt([{"memory_id": "1"}], [{"event_name": "毕业"}])
    assert "毕业" in knowledge
    merged = get_composite_contexts_merge_prompt([{"event_name": "毕业"}])
    assert "毕业" in merged


def test_prompts_omit_theme_tags():
    assert not hasattr(info_prompts, "get_theme_tags_prompt")
    assert not hasattr(info_prompts, "THEME_TAGS_PROMPT_EN")
    assert not hasattr(info_prompts, "THEME_TAGS_PROMPT_ZH")
    for text in (
        COMPOSITE_CONTEXT_PROMPT_EN,
        COMPOSITE_CONTEXT_PROMPT_ZH,
        COMPOSITE_CONTEXTS_MERGE_PROMPT_EN,
        COMPOSITE_CONTEXTS_MERGE_PROMPT_ZH,
    ):
        assert '"theme"' not in text
        assert "theme_tag" not in text
    assert "Theme hints:" not in COMPOSITE_CONTEXT_PROMPT_EN
    assert "主题线索" not in COMPOSITE_CONTEXT_PROMPT_ZH
    assert "Preserve/merge theme tags" not in COMPOSITE_CONTEXTS_MERGE_PROMPT_EN
    assert "保留/合并 theme" not in COMPOSITE_CONTEXTS_MERGE_PROMPT_ZH

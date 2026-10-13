"""
复合情境（Composite Context）提取的Prompt模板
使用结构化格式，支持中英文版本
"""
import os

# 获取prompt语言配置，默认为中文
PROMPT_LANGUAGE = os.getenv("PROMPT_LANGUAGE", "zh").lower()


def format_prompt(template: str, variables: dict) -> str:
    """
    格式化prompt模板，替换变量

    Args:
        template: 包含{变量名}的模板字符串
        variables: 变量字典

    Returns:
        格式化后的prompt
    """
    return template.format(**variables)


def get_prompt(english_prompt: str, chinese_prompt: str) -> str:
    """
    根据配置选择英文或中文prompt

    Args:
        english_prompt: 英文prompt
        chinese_prompt: 中文prompt

    Returns:
        选中的prompt
    """
    if PROMPT_LANGUAGE in ('zh', 'chinese'):
        return chinese_prompt
    else:
        return english_prompt


# ========== 统一的输出格式（两种语言复用） ==========
# 注意：JSON模板大括号可能会干扰 format_prompt
# 用`{{`和`}}`转义所有字面量大括号（详见python format文档）
OUTPUT_FORMAT = """
<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {{
      "reason": "<brief reasoning about the composite contexts>",
      "composite_contexts": [
        {{
          "event_name": "<event name>",
          "event_description": "<event description>",
          "memory_ids": "<list of memory ids>",
          "start_date": "<start date>",
          "end_date": "<end date (can be same as start_date)>",
          "location": "<location>",
          "fuzzy_time": "<required,aggregated fuzzy time cues or leave empty string>",
          "fuzzy_location": "<required, aggregated fuzzy location cues or leave empty string>",
          "is_multi_days": <boolean>,
          "importance": <int(1-3)>
        }}
      ]
    }}
  ```
</output_format>
"""

# ========== 英文Prompt ==========

COMPOSITE_CONTEXT_PROMPT_EN = """
<task>
  Generate a list of COMPOSITE CONTEXTS inferred from the given memory data.
</task>

<instructions>
  Composite context refers to a combination of:
  - Time
  - Location
  - People
  - Objects
  - Environment
  - Activities

  Contexts can be inferred from:
  - Explicit content (e.g., text explicitly describing an event)
  - Implicit cues (e.g., multiple location changes indicating travel)

  Focus on important contexts such as:
  - Travel
  - Conferences
  - Important meetings

  De-emphasize trivial events.

  For each composite context:
  - Identify related episodic memory IDs based on:
      • Time overlap
      • Location match
      • Content mention
  - Rate importance (1–3):
      3 → Very major event (multi-day or highly important)
      2 → Moderately important
      1 → Minor event

  Data fields:
  - Precise fields: time, address_full/address_nearest_poi; prefer these when present.
  - Fuzzy fallbacks: fuzzy_time, fuzzy_location; when precise data is missing, use fuzzy cues and note uncertainty in reasoning. NOTE that fuzzy_time and fuzzy_location should be included in the output even if they are empty strings.(When exact time and location are present, fuzzy_time and fuzzy_location should be empty strings.)
  - Multiple events: if the window contains multiple distinct events, output multiple composite_contexts rather than merging them.
</instructions>

<examples>
  Example composite contexts:
  - "An academic conference"
  - "Trip to Salt Lake City"
  - "Traveling to hometown"
  - "Location changed from Seattle to Irvine"
  - "Camping trip"
  - "Birthday celebration"
  - "Graduation ceremony"
  - "First day in university"
</examples>
""".strip() + "\n\n" + OUTPUT_FORMAT + """
<input>
  {memory_list}
</input>
"""

# ========== 中文Prompt ==========

COMPOSITE_CONTEXT_PROMPT_ZH = """
<task>
  根据给定的记忆数据，生成复合情境（COMPOSITE CONTEXT）列表。
</task>

<instructions>
  复合情境指时间、地点、人物、物体、环境与活动的组合。

  可从以下信息中推断：
  - 显性内容（如文本中描述的事件）
  - 隐含线索（如多次地点变化暗示旅行）

  请重点关注重要情境，例如：
  - 旅行
  - 会议
  - 重要会晤

  忽略琐碎事件。

  对每个复合情境：
  - 根据以下条件识别相关记忆ID：
      • 时间（记忆发生在事件期间）
      • 地点（记忆发生在事件地点）
      • 内容（记忆提到该事件）
  - 评定重要性（1–3）：
      3 → 非常重要（多日或高度重要）
      2 → 中等重要
      1 → 次要事件

  数据字段说明：
  - 精确字段：time、address_full/address_nearest_poi；若存在优先使用。
  - 模糊兜底：fuzzy_time、fuzzy_location；缺少精确时间/地点时，用这些线索推断并在结果中体现不确定性。注意！fuzzy_time和fuzzy_location应该包含在输出中，即使它们是空字符串(存在准确时间和定位信息时)。
  - 多事件提示：如果窗口包含多个独立事件，请输出多条 composite_contexts，不要合并。
</instructions>

<examples>
  复合情境类型示例：
  - 学术会议
  - 盐湖城之旅
  - 返乡旅行
  - 地点从西雅图变为尔湾
  - 露营旅行
  - 生日庆祝
  - 毕业典礼
  - 大学第一天
</examples>
""".strip() + "\n\n" + OUTPUT_FORMAT + """
<input>
  {memory_list}
</input>
"""

# ========== 主调用接口函数 ==========

def get_composite_context_prompt(memory_list: list) -> str:
    """
    获取最终可用的复合情境提取Prompt。

    Args:
        memory_list: 结构化的memory列表，每个内容包括memory_id，还有各种memory_info

    Returns:
        str: 格式化后的Prompt字符串
    """
    prompt_template = get_prompt(COMPOSITE_CONTEXT_PROMPT_EN, COMPOSITE_CONTEXT_PROMPT_ZH)
    # memory_list建议转为字符串（如json.dumps）后再传给prompt
    # 此处以简单字符串化（可视具体设计调整为json/dumps/pretty-print格式）
    import json
    memory_list_str = json.dumps(memory_list, ensure_ascii=False, indent=2)
    return format_prompt(prompt_template, {"memory_list": memory_list_str})


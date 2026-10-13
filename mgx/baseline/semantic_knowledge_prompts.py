"""
语义知识（Semantic Knowledge）提取的Prompt模板
文件：semantic_knowledge_prompts.py
使用结构化格式，支持中英文版本
"""
import os

# 获取prompt语言配置，默认为中文
PROMPT_LANGUAGE = os.getenv("PROMPT_LANGUAGE", "zh").lower()


def format_prompt(template: str, variables: dict) -> str:
    """
    格式化prompt模板，替换变量
    """
    return template.format(**variables)


def get_prompt(english_prompt: str, chinese_prompt: str) -> str:
    """
    根据配置选择英文或中文prompt
    """
    if PROMPT_LANGUAGE in ("zh", "chinese"):
        return chinese_prompt
    else:
        return english_prompt


# ========== 统一输出格式 ==========

OUTPUT_FORMAT = """
<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {{
      "reason": "<brief reasoning about the inferring process>",
      "knowledge": [
        {{
          "knowledge": "<string>"
        }}
      ]
    }}
  ```
</output_format>
"""

INPUT_FORMAT = """
<input>
  <memories>
    {structured_memories}
  </memories>
  <composite_contexts>
    {composite_contexts}
  </composite_contexts>
</input>
"""

# ========== 英文 Prompt ==========

SEMANTIC_KNOWLEDGE_PROMPT_EN = """
<system_instruction>
  You are an intelligent agent capable of generating a list of FACTS or KNOWLEDGE (referred to as "knowledge" below)
  that can be inferred from the given memory and the related composite contexts.
  Focus on relatively important, high-level semantic knowledge and less on trivial events.
  Avoid specific details about individual media.
  The knowledge should be detailed and self-contained.

  Also identify the most representative episodic memories that contribute to the understanding of each knowledge item.
  Use the "memory_ids" list in each item to include those representative memories (ordered by representativeness).
</system_instruction>

<examples>
  Example semantic knowledge with reasoning:

  - Knowledge: The person attended the CHI conference in Honolulu in 2024.
    Reasoning: Multiple event entries and travel memories mention “CHI 2024” and “Honolulu,” indicating the person’s attendance at that conference.

  - Knowledge: Jason’s birthday is on March 18.
    Reasoning: A chat message wishing “Happy birthday, Jason!” on March 18 implies that Jason’s birthday is on this date.

  - Knowledge: The user prefers lactose-free milk.
    Reasoning: Grocery receipts and shopping logs repeatedly include lactose-free milk, suggesting a consistent preference and possible lactose intolerance.

  - Knowledge: The user frequently travels for academic conferences.
    Reasoning: Several composite contexts show travel events related to conferences (e.g., CHI, CSCW, UIST), revealing a pattern of frequent academic travel.

  - Knowledge: The user’s primary residence is in San Francisco.
    Reasoning: Most location-tagged memories, including home photos and commute logs, are associated with San Francisco, establishing it as the main residence.

  - Knowledge: The user collaborates closely with Dr. Emily Chen.
    Reasoning: Multiple project documents, emails, and meeting records reference joint research with Emily Chen, indicating sustained collaboration.

  - Knowledge: The user’s travel frequency increases during summer.
    Reasoning: Travel-related memories cluster around June–August across multiple years, showing a recurring seasonal pattern.
</examples>


<instructions>
  Produce concise, generalizable statements capturing enduring facts or semantic relationships (not per-image minutiae).
  Each knowledge item must be self-contained and specific enough to stand alone.
  Prefer aggregations across multiple related memories/composite contexts when appropriate.

  When selecting representative episodic memories:
  - Choose the few most informative memory_ids.
  - Ensure diversity in time and context if useful.
  - Order them by representativeness (most → least).

  Data fields:
  - Precise time/location: time, address_full/address_nearest_poi; prefer when available.
  - Fuzzy fallbacks: fuzzy_time, fuzzy_location; use these cues if precise data is missing and note uncertainty when applicable. NOTE that fuzzy_time and fuzzy_location should be included in the output even if they are empty strings.(When exact time and location are present, fuzzy_time and fuzzy_location should be empty strings.)
</instructions>
""".strip() + "\n\n" + OUTPUT_FORMAT + "\n\n" +  INPUT_FORMAT

# ========== 中文 Prompt ==========

SEMANTIC_KNOWLEDGE_PROMPT_ZH = """
<system_instruction>
  你是一名智能助手，可根据给定的记忆与相关复合情境，生成可推断出的事实或知识（下称“knowledge”）。
  请重点产出重要的、高层语义知识，弱化琐碎事件；避免涉及单条媒体的具体细节。
  输出的每条知识应当详实且自洽、可独立理解。

  同时识别对理解该知识最具代表性的情景记忆（episodic memories），
  并将其以 "memory_ids" 列表形式包含在知识项中（按代表性从高到低排序）。
</system_instruction>

<examples>
  语义知识示例（包含推理说明）：

  - 知识：此人在2024年参加了火奴鲁鲁举办的CHI学术会议。
    推理：多条事件记录与旅行记忆中提及“CHI 2024”和“Honolulu”，推断其确实出席了该会议。

  - 知识：Jason的生日是3月18日。
    推理：聊天记录中在3月18日出现“生日快乐，Jason！”的祝福信息，表明Jason的生日在当天。

  - 知识：用户偏好无乳糖牛奶。
    推理：多次购物收据均显示购买无乳糖牛奶，反映出持续的消费习惯与可能的乳糖不耐受。

  - 知识：用户经常因学术会议出差。
    推理：多条复合情境显示与学术会议相关的旅行（如CHI、CSCW、UIST），形成规律性出行模式。

  - 知识：用户主要居住在旧金山。
    推理：多数带有地理标签的记忆（如家庭照片、通勤记录）均位于旧金山，说明其为主要居住地。

  - 知识：用户与Emily Chen博士保持长期合作。
    推理：多份项目文档、邮件及会议记录均提及与Emily Chen的联合研究，显示持续合作关系。

  - 知识：用户在夏季的旅行频率更高。
    推理：历年6–8月间出现大量旅行类记忆，揭示出稳定的季节性出行规律。
</examples>


<instructions>
  产出能够概括稳定事实或语义关系的陈述（而非逐条媒体的细节）。
  每条知识应可独立理解、具有普遍意义。
  当合适时，对多条相关记忆/复合情境进行归纳总结。

  关于代表性记忆选择：
  - 仅选择最具信息量的少量 memory_ids；
  - 必要时涵盖不同时间或场景；
  - 按代表性从高到低排序。

  数据字段说明：
  - 精确时间/地点：time、address_full/address_nearest_poi；如有优先使用。
  - 模糊兜底：fuzzy_time、fuzzy_location；缺少精确字段时使用这些线索，并在不确定时标注。注意！fuzzy_time和fuzzy_location应该包含在输出中，即使它们是空字符串(存在准确时间和定位信息时)。
</instructions>
""".strip() + "\n\n" + OUTPUT_FORMAT + "\n\n" + INPUT_FORMAT

# ========== 主调用接口函数 ==========

def get_semantic_knowledge_prompt(
    structured_memories: list,
    composite_contexts: list,
) -> str:
    """
    获取最终可用的语义知识提取 Prompt。

    Args:
        structured_memories: 结构化的memory列表，每个内容包括memory_id，还有各种memory_info
        composite_contexts: 复合情境列表，每个内容包括composite_context_id还有内容

    Returns:
        str: 格式化后的Prompt字符串
    """
    prompt_template = get_prompt(SEMANTIC_KNOWLEDGE_PROMPT_EN, SEMANTIC_KNOWLEDGE_PROMPT_ZH)
    return format_prompt(prompt_template, {"structured_memories": structured_memories, "composite_contexts": composite_contexts})


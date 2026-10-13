"""
合并（Merge）相关的Prompt模板
用于跨窗口的composite contexts和semantic knowledge合并
使用结构化格式，支持中英文版本
"""
import os
import json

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


# ========== Composite Contexts合并Prompt ==========

COMPOSITE_CONTEXTS_MERGE_OUTPUT_FORMAT = """
<output_format>
NOTE: ALL KEYS ARE REQUIRED
  AN EVENT IS ONE UNQIUE ACTIVITY OR EXPERIENCE THAT OCCURS AT A SPECIFIC TIME AND LOCATIONS, DO NOT MERGE EVENTS THAT ARE NOT THE SAME. (EX: TWO DIFFERENT ACTIVITIES IN THE SAME LOCATION OR AT SAME DAY MAY SHOULD NOT BE MERGED). ONLY MERGE EVENTS THAT ARE THE SAME ACTIVITY OR EXPERIENCE.
  ```json
    {{
      "can_merge": <boolean> IF NO MERGE iS NEEDED, LEAVE merged_contexts EMPTY [],
      "reason": "<reason for merging or not merging>",
      "merged_contexts": [
        {{
          "event_name": "<event name>",
          "event_description": "<event description>",
          "memory_ids": ["<list of memory ids>"],
          "start_date": "<start date>",
          "end_date": "<end date>",
          "location": "<location>",
          "is_multi_days": <boolean>,
          "importance": <int(1-3)>
        }}
      ]
    }}
  ```
</output_format>
"""

COMPOSITE_CONTEXTS_MERGE_PROMPT_EN = """
<task>
  Determine whether the given composite contexts describe the same event or related events, and if so, merge them.
</task>

<instructions>
  Analyze the provided composite contexts and determine if they should be merged:
  
  - If contexts describe the SAME event (same time, location, and activity, or highly related):
    * Merge them into one or more unified contexts
    * Combine memory_ids from all merged contexts
    * Extend the time range (earliest start_date to latest end_date)
    * Unify location descriptions (use the most detailed or comprehensive one)
    * Keep the highest importance value
    * Update is_multi_days if the merged event spans multiple days
  
  - If contexts describe DIFFERENT events:
    * Do not merge them
    * Return can_merge=false and keep the original contexts
  
  When merging:
  - Preserve all important information
  - Create a more comprehensive event description
  - Ensure memory_ids are properly combined (as a list)
</instructions>

<examples>
  Example 1 - Should merge:
  Input contexts:
  - "Trip to Salt Lake City" (2024-05-01 to 2024-05-01, Salt Lake City, importance: 2)
  - "Traveling to Salt Lake City" (2024-05-01 to 2024-05-01, Salt Lake City, importance: 1)
  Output: can_merge=true, merged to "Trip to Salt Lake City" (2024-05-01 to 2024-05-01, Salt Lake City, importance: 2)
  
  Example 2 - Should not merge:
  Input contexts:
  - "Academic conference" (2024-05-01 to 2024-05-03, Honolulu, importance: 3)
  - "Birthday celebration" (2024-05-10 to 2024-05-10, San Francisco, importance: 2)
  Output: can_merge=false (different events, different times and locations)
</examples>
""".strip() + "\n\n" + COMPOSITE_CONTEXTS_MERGE_OUTPUT_FORMAT

COMPOSITE_CONTEXTS_MERGE_PROMPT_ZH = """
<task>
  判断给定的复合情境是否描述同一事件或相关事件，如果是则合并它们。
</task>

<instructions>
  分析提供的复合情境，判断是否应该合并：
  
  - 如果情境描述的是同一事件（时间、地点、活动相同或高度相关）：
    * 将它们合并为一个或多个统一的情境
    * 合并所有被合并情境的memory_ids
    * 扩展时间范围（最早的start_date到最晚的end_date）
    * 统一地点描述（使用最详细或最全面的描述）
    * 保留最高的importance值
    * 如果合并后的事件跨越多天，更新is_multi_days
  
  - 如果情境描述的是不同事件：
    * 不合并它们
    * 返回can_merge=false并保留原始情境
  
  合并时：
  - 保留所有重要信息
  - 创建更全面的事件描述
  - 确保memory_ids正确合并（作为列表）
</instructions>

<examples>
  示例1 - 应该合并：
  输入情境：
  - "临海市望天台公园游览" (2025-04-05, 临海市, importance: 2)
  - "临海市望天台游览" (2025-04-05, 临海市, importance: 1)
  输出：can_merge=true，合并为"临海市望天台公园游览" (2025-04-05, 临海市, importance: 2)
  
  示例2 - 不应该合并：
  输入情境：
  - "学术会议" (2024-05-01 to 2024-05-03, 火奴鲁鲁, importance: 3)
  - "生日庆祝" (2024-05-10, 旧金山, importance: 2)
  输出：can_merge=false（不同事件，不同时间和地点）
</examples>
""".strip() + "\n\n" + COMPOSITE_CONTEXTS_MERGE_OUTPUT_FORMAT


def get_composite_contexts_merge_prompt(contexts: list) -> str:
    """
    获取Composite Contexts合并的Prompt
    
    Args:
        contexts: 待合并的composite contexts列表
    
    Returns:
        str: 格式化后的Prompt字符串
    """
    prompt_template = get_prompt(COMPOSITE_CONTEXTS_MERGE_PROMPT_EN, COMPOSITE_CONTEXTS_MERGE_PROMPT_ZH)
    contexts_str = json.dumps(contexts, ensure_ascii=False, indent=2)
    return format_prompt(prompt_template, {"contexts": contexts_str}) + f"\n\n<input>\n{contexts_str}\n</input>"


# ========== Semantic Knowledge合并Prompt ==========

SEMANTIC_KNOWLEDGE_MERGE_OUTPUT_FORMAT = """
<output_format>
NOTE: ALL KEYS ARE REQUIRED
  A KNOWLEDGE IS ONE CONCISE AND SELF-CONTAINED FACT OR INFORMATION THAT CAN BE INFERRED FROM THE GIVEN MEMORY AND THE RELATED COMPOSITE CONTEXTS. DO NOT MERGE KNOWLEDGE THAT ARE NOT THE SAME. (EX: TWO DIFFERENT FACTS ABOUT THE SAME PERSON OR AT SAME DAY MAY SHOULD NOT BE MERGED). ONLY MERGE KNOWLEDGE THAT ARE THE SAME FACT OR INFORMATION.
  ```json
    {{
      "can_merge": <boolean> IF NO MERGE iS NEEDED, LEAVE merged_knowledge EMPTY [],
      "reason": "<reason for merging or not merging>",
      "merged_knowledge": [
        {{
          "knowledge": "<merged knowledge text>",
          "memory_ids": ["<list of memory ids>"]
        }}
      ]
    }}
  ```
</output_format>
"""

SEMANTIC_KNOWLEDGE_MERGE_PROMPT_EN = """
<task>
  Determine whether the given knowledge items describe the same fact or related facts, and if so, merge them.
</task>

<instructions>
  Analyze the provided knowledge items and determine if they should be merged:
  
  - If knowledge items describe the SAME fact (same content or highly similar):
    * Merge them into one or more unified knowledge items
    * Combine knowledge text (remove redundancy, keep more complete information)
    * Combine memory_ids from all merged items
  
  - If knowledge items describe DIFFERENT facts:
    * Do not merge them
    * Return can_merge=false and keep the original knowledge items
  
  When merging:
  - Create a more comprehensive and self-contained knowledge statement
  - Remove redundant information
  - Ensure memory_ids are properly combined (as a list)
  - Preserve all important details
</instructions>

<examples>
  Example 1 - Should merge:
  Input knowledge:
  - "The user visited Linhai Ancient City on April 5, 2025."
  - "The user traveled to Linhai Ancient City on April 5, 2025."
  Output: can_merge=true, merged to "The user visited and traveled to Linhai Ancient City on April 5, 2025."
  
  Example 2 - Should not merge:
  Input knowledge:
  - "The user attended the CHI conference in Honolulu in 2024."
  - "The user prefers lactose-free milk."
  Output: can_merge=false (different facts, unrelated topics)
</examples>
""".strip() + "\n\n" + SEMANTIC_KNOWLEDGE_MERGE_OUTPUT_FORMAT

SEMANTIC_KNOWLEDGE_MERGE_PROMPT_ZH = """
<task>
  判断给定的知识条目是否描述同一事实或相关事实，如果是则合并它们。
</task>

<instructions>
  分析提供的知识条目，判断是否应该合并：
  
  - 如果知识条目描述的是同一事实（内容相同或高度相似）：
    * 将它们合并为一个或多个统一的知识条目
    * 合并知识文本（去除冗余，保留更完整的信息）
    * 合并所有被合并条目的memory_ids
  
  - 如果知识条目描述的是不同事实：
    * 不合并它们
    * 返回can_merge=false并保留原始知识条目
  
  合并时：
  - 创建更全面且自洽的知识陈述
  - 去除冗余信息
  - 确保memory_ids正确合并（作为列表）
  - 保留所有重要细节
</instructions>

<examples>
  示例1 - 应该合并：
  输入知识：
  - "用户于2025年4月5日参观了临海古城。"
  - "用户于2025年4月5日游览了临海古城。"
  输出：can_merge=true，合并为"用户于2025年4月5日参观并游览了临海古城。"
  
  示例2 - 不应该合并：
  输入知识：
  - "用户在2024年参加了火奴鲁鲁举办的CHI学术会议。"
  - "用户偏好无乳糖牛奶。"
  输出：can_merge=false（不同事实，不相关主题）
</examples>
""".strip() + "\n\n" + SEMANTIC_KNOWLEDGE_MERGE_OUTPUT_FORMAT


def get_semantic_knowledge_merge_prompt(knowledge_list: list) -> str:
    """
    获取Semantic Knowledge合并的Prompt
    
    Args:
        knowledge_list: 待合并的knowledge列表
    
    Returns:
        str: 格式化后的Prompt字符串
    """
    prompt_template = get_prompt(SEMANTIC_KNOWLEDGE_MERGE_PROMPT_EN, SEMANTIC_KNOWLEDGE_MERGE_PROMPT_ZH)
    knowledge_str = json.dumps(knowledge_list, ensure_ascii=False, indent=2)
    return format_prompt(prompt_template, {"knowledge_list": knowledge_str}) + f"\n\n<input>\n{knowledge_str}\n</input>"


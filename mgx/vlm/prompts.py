"""图片信息提取 Prompt 模板（中/英文），含 objects 列表。"""

AI_SEMANTICS_PROMPT_EN = """
<task>Analyze this photo and extract the following information.</task>

<instructions>
1. caption: Generate a concise descriptive caption (1-2 sentences, covering the main subject, key visual elements, and important context).
2. activity: Infer what activity the people in the photo are engaged in (e.g., working, exercising, dining, socializing). Return empty string "" if uncertain.
3. fuzzy_time: Infer approximate time from visible clues (season, month range, day/night, holiday indicators, life stage of subjects). Use comma-separated short phrases. Return empty string "" if no reasonable inference.
4. fuzzy_location: Infer approximate location from visible clues (venue type, architectural style, natural/urban landscape, cultural markers). Use comma-separated short phrases. Return empty string "" if no reasonable inference.
5. objects: List the distinct, clearly visible objects/things in the photo as short noun phrases (at most 20, no duplicates, no people). Return [] if none.
</instructions>

<output_format>
Return STRICTLY JSON only, no other text:
{"caption": "...", "activity": "...", "fuzzy_time": "...", "fuzzy_location": "...", "objects": ["...", "..."]}
</output_format>
"""

AI_SEMANTICS_PROMPT_ZH = """
<task>分析这张照片，提取以下信息。</task>

<instructions>
1. caption: 生成简洁的描述性标题（1-2句话，描述主要主题、关键视觉元素和重要上下文）。
2. activity: 推断照片中的人正在进行的活动（如工作、运动、用餐、社交等）。无法确定则返回空字符串""。
3. fuzzy_time: 根据可见线索推断大概时间（季节、月份区间、昼夜、节日特征、人物生命阶段）。使用逗号分隔的简短短语。无把握则返回空字符串""。
4. fuzzy_location: 根据可见线索推断大概地点（场地类型、建筑风格、自然/城市景观、文化标记）。使用逗号分隔的简短短语。无把握则返回空字符串""。
5. objects: 列出照片中清晰可见的不同物体/物品，用简短名词短语表示（最多20个，不重复，不包含人物）。没有则返回 []。
</instructions>

<output_format>
严格返回 JSON，不要输出其他内容：
{"caption": "...", "activity": "...", "fuzzy_time": "...", "fuzzy_location": "...", "objects": ["...", "..."]}
</output_format>
"""


def get_ai_semantics_prompt(locale: str = "zh") -> str:
    return AI_SEMANTICS_PROMPT_ZH if locale in ("zh", "chinese") else AI_SEMANTICS_PROMPT_EN

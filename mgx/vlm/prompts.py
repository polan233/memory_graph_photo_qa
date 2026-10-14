"""Photo info extraction prompts shared by the memory graph and the OmniQuery baseline (Chinese only)."""

SHARED_PROMPT = """
<task>分析这张照片，提取以下信息。</task>

<instructions>
1. caption：用 1-2 句话描述照片，包括主要主题、关键视觉元素和重要上下文。
2. activity：推断照片中的人正在进行的活动，如工作、运动、用餐、社交。无法确定时返回空字符串 ""。
3. fuzzy_time：根据可见线索推断大概时间，如季节、月份区间、昼夜、节日特征、人物生命阶段。用逗号分隔的简短短语。没有把握时返回空字符串 ""。
4. fuzzy_location：根据可见线索推断大概地点，如场地类型、建筑风格、自然或城市景观、文化标记。用逗号分隔的简短短语。没有把握时返回空字符串 ""。
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"caption": "...", "activity": "...", "fuzzy_time": "...", "fuzzy_location": "..."}
</output_format>
""".strip()

OBJECTS_PROMPT = """
<task>列出这张照片中清晰可见的物体。</task>

<instructions>
- 每个物体用简短名词短语表示，不重复，最多 20 个
- 包含动物
- 不包含人物
- 不要单独列出颜色、形状、纹理
- 没有物体时返回空列表
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"objects": ["...", "..."]}
</output_format>
""".strip()

ENVIRONMENT_PROMPT = """
<task>
  分析这张图片，推断拍摄环境。
</task>

<instructions>
  - 用一句话描述可见的环境线索（不局限于单个标签）。
  - 涉及室内/户外、场地类型、明显设施、标识牌、灯光、座椅/舞台/背景板等能缩小场景的线索。
  - 即便不确定，也给出尽力的描述，不要留空。
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"reason": "<简要说明为什么推断是这个环境>", "environment": "<一句话描述环境和线索>"}
</output_format>
""".strip()

OCR_PROMPT = """
<task>识别这张图片中所有可见的文字。</task>

<instructions>
  - 包括标志、标签和物体上的文字，屏幕上的文字，可读的手写文字，任何语言的文字，数字和符号
  - 每段独立的文字作为 text_blocks 中的一项
  - all_text 是所有文字按阅读顺序合并成的一个字符串
  - 没有文字时 text_blocks 返回空列表，all_text 返回空字符串 ""
</instructions>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{"text_blocks": ["...", "..."], "all_text": "..."}
</output_format>
""".strip()

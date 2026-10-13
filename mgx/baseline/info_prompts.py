"""
图片信息提取的Prompt模板
使用结构化格式，支持中英文版本
"""
import os

# 获取prompt语言配置，默认为中文
PROMPT_LANGUAGE = os.getenv("PROMPT_LANGUAGE", "zh").lower()




def get_prompt(english_prompt: str, chinese_prompt: str) -> str:
    """
    根据配置选择英文或中文prompt
    
    Args:
        english_prompt: 英文prompt
        chinese_prompt: 中文prompt
        
    Returns:
        选中的prompt
    """
    if PROMPT_LANGUAGE == 'zh' or PROMPT_LANGUAGE == 'chinese':
        return chinese_prompt
    else:
        return english_prompt


# ========== 提取物品元素 ==========

EXTRACT_OBJECTS_PROMPT_EN = """
<task>
  Analyze this image carefully and list all visible object elements.
</task>

<instructions>
  Include but not limited to:
  - Animals (if any)
  - Physical objects (furniture, equipment, tools, etc.)
  - Specific visual features (colors, shapes, textures, etc.)

  Return a concise list format, one item per line, ONLY RETURN ITEM NAMES WITHOUT NUMERING OR SYMBOLS.
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<brief reasoning about what objects are visible in the image>",
      "objects": ["<object name>", "..."] or []
    }
  ```
</output_format>
"""

EXTRACT_OBJECTS_PROMPT_ZH = """
<task>
  仔细分析这张图片，列出所有可见的物品元素。
</task>

<instructions>
  包括但不限于：
  - 动物（如果有）
  - 物理对象（家具、设备、工具等）
  - 特定的视觉特征（颜色、形状、纹理等）

  以简洁的列表格式返回，每行一个物品，只返回物品名称，不要添加编号或符号。
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<简要说明图片中可见的物品>",
      "objects": ["<物品名称>", "..."] 或者 []
    }
  ```
</output_format>
"""

EXTRACT_OBJECTS_PROMPT = get_prompt(EXTRACT_OBJECTS_PROMPT_EN, EXTRACT_OBJECTS_PROMPT_ZH)


# ========== 提取环境（允许长描述，尽量列出线索） ==========

EXTRACT_ENVIRONMENT_PROMPT_EN = """
<task>
  Analyze this image and infer the environment where it was taken.
</task>

<instructions>
  - Describe visible environmental clues in a concise sentence (not limited to a single label).
  - Mention indoor/outdoor, venue type, notable fixtures, signage, lighting, seating, backdrop, and any hints that narrow down the scene.
  - If uncertain, still provide the best-effort description; avoid leaving it empty.
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<brief reasoning about why you infer this environment>",
      "environment": "<one-sentence description of the environment and cues>"
    }
  ```
</output_format>
"""

EXTRACT_ENVIRONMENT_PROMPT_ZH = """
<task>
  分析这张图片，推断拍摄环境。
</task>

<instructions>
  - 用一句话描述可见的环境线索（不局限于单个标签）。
  - 涉及室内/户外、场地类型、明显设施、标识牌、灯光、座椅/舞台/背景板等能缩小场景的线索。
  - 即便不确定，也给出尽力的描述，不要留空。
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<简要说明为什么推断是这个环境>",
      "environment": "<一句话描述环境和线索>"
    }
  ```
</output_format>
"""

EXTRACT_ENVIRONMENT_PROMPT = get_prompt(EXTRACT_ENVIRONMENT_PROMPT_EN, EXTRACT_ENVIRONMENT_PROMPT_ZH)

# ========== 推断模糊时间与地点线索 ==========

EXTRACT_FUZZY_TIME_LOCATION_PROMPT_EN = """
<task>
Infer fuzzy time and location cues strictly from visible visual evidence in the image.
</task>

<rules>
- Reasoning based on directly observable visual elements.
- If time or location cannot be reasonably inferred, explain why in "reason" and output empty string "" for that field.
- "reason" may be detailed.
- "fuzzy_time" and "fuzzy_location" must use short noun phrases only.
- No full sentences in fuzzy_time or fuzzy_location.
- Keep fuzzy_time and fuzzy_location concise comma-separated phrases.
- DO NOT INCLUDE reasoning or explanation in fuzzy_time or fuzzy_location.
</rules>

<definition>
Fuzzy time cues include:
season, month-range, daytime/night, holiday indicators, 
subject life stage (childhood, youth, adulthood, middle-age, elderly).
DO NOT INCLUDE if can't be reasonably inferred.

Fuzzy location cues:
visible language, architecture style, venue type, landscape, transportation, clothing style, brand/logo, cultural markers.
DO NOT INCLUDE if can't be reasonably inferred.

</definition>

<output_format>
ALL KEYS REQUIRED

```json
{
  "reason": "<Think step by step, analysis based only on visible cues; may explain uncertainty>",
  "fuzzy_time": "<comma-separated short phrases OR empty string>",
  "fuzzy_location": "<comma-separated short phrases OR empty string>"
}
```
</output_format>
"""

EXTRACT_FUZZY_TIME_LOCATION_PROMPT_ZH = """
<task>
根据图片中可见的视觉信息，推断照片的时间与地点信息。
</task>

<rules>
- 仅基于直接可观察到的视觉元素进行推理。
- 若无法合理判断时间或地点，请在 "reason" 中说明原因，并在对应字段输出空字符串 ""。
- "reason" 可以较为详细。
- "fuzzy_time" 与 "fuzzy_location" 必须使用简短名词短语。
- 禁止在 fuzzy_time 和 fuzzy_location 中使用完整句。使用简洁的逗号分隔短语表达。
- 禁止在 fuzzy_time 和 fuzzy_location 中包含推理或解释。
</rules>

<definition>
模糊时间线索包括：
季节、月份区间、昼夜、节日特征、主要人物生命阶段（童年、青年、成年、中年、老年）。
DO NOT INCLUDE if can't be reasonably inferred.


模糊地点线索包括：
可见语言、建筑风格、场地类型、自然/城市景观、交通工具、服饰风格、品牌/Logo、文化标记。
DO NOT INCLUDE if can't be reasonably inferred.
</definition>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
```json
{
  "reason": "<逐步思考，仅基于可见线索的分析，可说明不确定性>",
  "fuzzy_time": "<逗号分隔的简短短语 或 空字符串>",
  "fuzzy_location": "<逗号分隔的简短短语 或 空字符串>"
}
```
</output_format>
"""

EXTRACT_FUZZY_TIME_LOCATION_PROMPT = get_prompt(
    EXTRACT_FUZZY_TIME_LOCATION_PROMPT_EN,
    EXTRACT_FUZZY_TIME_LOCATION_PROMPT_ZH,
)

# ========== 提取活动 ==========

EXTRACT_ACTIVITY_PROMPT_EN = """
<task>
  Analyze this image and infer the activity or action taking place.
</task>

<instructions>
  Activities may include: Exercise (e.g., cardio session, strength training), Work, Rest, Social interaction, etc.
  Return only the activity name. If uncertain, return "Unknown".
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<brief reasoning about why you infer this activity>",
      "activity": "<activity name or Unknown>"
    }
  ```
</output_format>
"""

EXTRACT_ACTIVITY_PROMPT_ZH = """
<task>
  分析这张图片，推断正在进行的活动或行为。
</task>

<instructions>
  活动可能包括：运动（如cardio session、力量训练）、工作、休息、社交等。因为输入都是照片，所以严禁直接输出合照、拍照。
  只返回活动名称。如果无法确定，返回"未知"。
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<简要说明为什么推断是这个活动>",
      "activity": "<活动名称或未知>"
    }
  ```
</output_format>
"""

EXTRACT_ACTIVITY_PROMPT = get_prompt(EXTRACT_ACTIVITY_PROMPT_EN, EXTRACT_ACTIVITY_PROMPT_ZH)


# ========== 提取情绪 ==========

EXTRACT_EMOTION_PROMPT_EN = """
<task>
  Analyze this image and infer the emotion or emotional atmosphere conveyed.
</task>

<instructions>
  Emotions may include: Happy, Calm, Tense, Excited, Tired, Focused, etc.
  Return only the emotion name. If uncertain, return "Unknown".
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<brief reasoning about why you infer this emotion>",
      "emotion": "<emotion name or Unknown>"
    }
  ```
</output_format>
"""

EXTRACT_EMOTION_PROMPT_ZH = """
<task>
  分析这张图片，推断图片中传达的情绪或情感氛围。
</task>

<instructions>
  情绪可能包括：快乐、平静、紧张、兴奋、疲惫、专注等。注意，如果图片中没有明显的情绪表达，返回“未知”。
  只返回情绪名称。如果无法确定，返回"未知"。
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<简要说明为什么推断是这个情绪>",
      "emotion": "<情绪名称或未知>"
    }
  ```
</output_format>
"""

EXTRACT_EMOTION_PROMPT = get_prompt(EXTRACT_EMOTION_PROMPT_EN, EXTRACT_EMOTION_PROMPT_ZH)


# ========== 提取所有信息 ==========

EXTRACT_ALL_PROMPT_EN = """
<task>
  Comprehensively analyze this image and extract all relevant information.
</task>

<instructions>
  Extract the following information:
  1. Objects: List all visible object elements (animals, physical objects, visual features)
  2. Environment: Infer the environment (e.g., GYM, Office, Outdoor)
  3. Activity: Infer the activity or action (e.g., cardio session, working)
  4. Emotion: Infer the emotion or emotional atmosphere (e.g., Happy, Focused)

  For each category, provide reasoning and the result. If uncertain about any category, use "Unknown".
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<overall reasoning about the image content>",
      "objects": ["<object>", "..."] or [],
      "environment": "<environment name or Unknown>",
      "activity": "<activity name or Unknown>",
      "emotion": "<emotion name or Unknown>"
    }
  ```
</output_format>
"""

EXTRACT_ALL_PROMPT_ZH = """
<task>
  全面分析这张图片，提取所有相关信息。
</task>

<instructions>
  提取以下信息：
  1. 物品：列出所有可见的物品元素（动物、物理对象、视觉特征）
  2. 环境：推断环境（如GYM、办公室、户外）
  3. 活动：推断活动或行为（如cardio session、工作）
  4. 情绪：推断情绪或情感氛围（如快乐、放松），如果无法确定，返回“未知”

  对于每个类别，提供推理过程和结果。如果无法确定，使用"未知"。
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<对图片内容的整体推理>",
      "objects": ["<物品>", "..."] 或者 [],
      "environment": "<环境名称或未知>",
      "activity": "<活动名称或未知>",
      "emotion": "<情绪名称或未知>"
    }
  ```  
</output_format>
"""

EXTRACT_ALL_PROMPT = get_prompt(EXTRACT_ALL_PROMPT_EN, EXTRACT_ALL_PROMPT_ZH)


# ========== 生成图片描述（Caption） ==========

EXTRACT_CAPTION_PROMPT_EN = """
<task>
  Generate a concise and descriptive caption for this image.
</task>

<instructions>
  Create a brief, informative caption that describes:
  - The main subject or scene
  - Key visual elements
  - Important context or setting
  
  The caption should be:
  - Concise (one to two sentences)
  - Descriptive and informative
  - Natural and readable
  - Focused on the most important aspects of the image
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<brief reasoning about what the image shows and key emphasis>",
      "caption": "<concise descriptive caption>"
    }
  ```
</output_format>
"""

EXTRACT_CAPTION_PROMPT_ZH = """
<task>
  为这张图片生成简洁的描述性标题。
</task>

<instructions>
  创建一个简洁、信息丰富的标题，描述：
  - 主要主题或场景
  - 关键视觉元素
  - 重要的上下文或环境
  
  标题应该：
  - 简洁（一到两句话）
  - 描述性强且信息丰富
  - 自然易读
  - 聚焦图片最重要的方面
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  ```json
    {
      "reason": "<简要说明图片显示的内容及标题重点>",
      "caption": "<图片的简洁描述性标题>"
    }
  ```
</output_format>
"""

EXTRACT_CAPTION_PROMPT = get_prompt(EXTRACT_CAPTION_PROMPT_EN, EXTRACT_CAPTION_PROMPT_ZH)


# ========== OCR提取文字 ==========

EXTRACT_TEXT_OCR_PROMPT_EN = """
<task>
  Extract all visible text from this image using OCR (Optical Character Recognition).
</task>

<instructions>
  Carefully identify and extract ALL text visible in the image, including:
  - Signs, labels, and text on objects
  - Text on screens or displays
  - Handwritten text (if readable)
  - Text in any language
  - Numbers and symbols
  
  For each piece of text, provide:
  - The exact text content
  - Its approximate location or context in the image (if relevant)
  
  If no text is found, return "No text detected".
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  <all extracted text combined into a single string, output as text>"
</output_format>
"""

EXTRACT_TEXT_OCR_PROMPT_ZH = """
<task>
  使用OCR（光学字符识别）从这张图片中提取所有可见文字。
</task>

<instructions>
  仔细识别并提取图片中所有可见的文字，包括：
  - 标志、标签和物体上的文字
  - 屏幕或显示器上的文字
  - 手写文字（如果可读）
  - 任何语言的文字
  - 数字和符号
  
  对于每段文字，提供：
  - 确切的文字内容
  - 其在图片中的大致位置或上下文（如果相关）
  
  如果未找到文字，返回"未检测到文字"。
</instructions>

<output_format>
NOTE: ALL KEYS ARE REQUIRED
  <输出纯文本，所有提取的文字合并为一个字符串>
</output_format>
"""

EXTRACT_TEXT_OCR_PROMPT = get_prompt(EXTRACT_TEXT_OCR_PROMPT_EN, EXTRACT_TEXT_OCR_PROMPT_ZH)

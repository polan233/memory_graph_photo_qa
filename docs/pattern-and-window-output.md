# Pattern 增产与滑窗照片减量

这次 1068 张的 run：三阶段 pattern 合并后 37 条（Stable 10、Contextual 20、Evolving 7）。图谱滑窗知识 1201 条，每条平均 4.4 个 `photo_ids`，最多 26 个。

## Pattern 多产出

不凑数。数据支持的规律现在被过早停掉或被小样本门槛丢掉。

- Stable：少于 5 张仍不输出。5–9 张可以输出，confidence 0.55–0.64。结束前必须看过城市、事件标签、季节这三类里集中度靠前的项，以及 `suggest_stable_exploration_plan` 给出的交叉对；有明确集中就输出。`max_turns` 80 → 120。
- Contextual：四种子类型都要尝试，有数据就输出，不再「至少 2 种即可结束」。`cross_analyze` 上限 5 → 12。合成 `max_turns` 80 → 120。
- Evolving：三阶段 sweep 每个时长桶比较的段对从 5 提到 12。

## 滑窗少挂照片

窗口大小不变。每条知识只留模型给出的前 3 个照片 id，当作最有代表性的证据，不再把窗口里的照片并成长名单。

- 图谱滑窗：写入前把 `photo_ids` 截到 3 个。合并提示也写明最多 3 个，不要把多个窗口的 id 全部并进去。
- OmniQuery：知识项的 `memory_ids` 同样截到 3 个。情境 `composite_contexts` 仍保留该事件的照片列表，不截。

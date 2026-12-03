# 用户实验分析脚本

日期：2026-12-03

依据 `research/FRAMING.md` 的四条 RQ 与指标表、`research/EXPERIMENT_PLAN.md` 第 9、10 节、`research/IMPLEMENTATION_GAPS.md` 的 G7。实现落在 `mgx/study/analysis.py` 与 `scripts/analyze_study.py`。不改 `mgx/study/rq3.py`、`scripts/analyze_rq3.py`，也不改 `mgx/study/knowledge_*.py`。

## 目标

读已经导出的评分表，按参与者汇总后做预定的 Wilcoxon 检验，写出 Markdown 报告和若干 CSV。题级敏感性分析在 Python 里做：线性混合模型，外加一个序数 logit。本机没有 statsmodels 时不拟合，报告注明缺库。

## 不做

- 不分析直接偏好 `preference`。
- 不读 `graph.db`、`baseline.db`，不调用模型接口。
- 不安装当前环境里没有的 Python 包。
- 不把练习 session 补进任何检验。
- 参与者少于 6 人时仍按同一公式计算，并在该检验下写明 p 值不能作推断。
- 不修改 `.gitignore`。`data/study_exports/` 已忽略，默认输出目录 `data/study_exports/analysis/` 落在其中。

## 环境

本机 `remiassist` 已有 scipy 1.16.3、pandas 3.0.3、scikit-learn 1.7.2、statsmodels 0.15.0。`scipy.stats.wilcoxon` 的 `zero_method` 默认是 `wilcox`，`method` 默认是 `auto`。版本下限写在 `pyproject.toml`，`requirements.txt` 钉同一版本。脚本用标准库 `csv` 读写表，用 scipy 做 Wilcoxon，用 scikit-learn 算 κ。scikit-learn 缺失时改用下面的 κ 公式。statsmodels 缺失时不拟合敏感性模型。有 statsmodels 时，混合模型通过它的公式接口拟合，并使用 pandas。

## 命令

```bash
python scripts/analyze_study.py \
  --ratings ratings.csv \
  [--knowledge knowledge_ratings.csv] \
  [--codes codes.csv] \
  [--rq3 rq3_questions.csv] \
  [--primary-coder NAME] \
  [--out-dir DIR]
```

`--out-dir` 缺省为 `<DATA_ROOT>/study_exports/analysis`。`DATA_ROOT` 缺省是仓库下的 `data`，因此默认路径是 `data/study_exports/analysis/`。目录不存在则创建。成功时退出码 0，并向 stdout 打印报告路径。`--ratings` 缺失、编码者名字对不上、题型标签不在允许集合内：向 stderr 写原因，退出码 2。

## 输入

CSV 为 UTF-8，允许 BOM。`csv.DictReader` 读取。

### ratings.csv

列以 `mgx/study/export.py` 的 `COLUMNS` 为准。分析必读：

`session_id`、`participant_id`、`phase`、`turn`、`status`、`skip_reason`、`graph_upa`、`graph_upc`、`baseline_upa`、`baseline_upc`、`rule_outcome`、`graph_failed`、`baseline_failed`。

缺任一必读列则报错退出。`preference` 不读。

### knowledge_ratings.csv

列以 `mgx/study/knowledge_export.py` 的 `COLUMNS` 为准。必读：`participant_id`、`source`、`subtype`、`time_quartile`、`score`。未传 `--knowledge` 时跳过 RQ4。

### 题型编码

列：`session_id,turn,type,coder`。`coder` 可缺，缺省编码者名字为 `default`。`type` 去掉首尾空白后只能是 `direct`、`aggregation`、`knowledge`、`other`。别的值报错退出，并指出行号。同一编码者对同一 `(session_id, turn)` 出现两条不同 `type` 时报错退出。未传 `--codes` 时跳过 RQ2、κ，以及按题型切开的题级表。

### rq3_questions.csv

可选。计划中的列见 `docs/superpowers/specs/2026-12-03-rq3-metrics-design.md`。本脚本只读它实际带上的列。某一分析用到的列不在时，跳过该分析，在报告里写出缺的列名。未传 `--rq3` 时整节跳过。

## 预处理

1. `participant_id` 去掉空白后若为空，用 `session_id` 代替，并计入「用 session 代替参与者」的行数。
2. `phase` 为 `practice` 的行全部拿出。计分、跳过原因、失败次数、题级表、RQ2、长表都不含这些行。报告写出被拿出的行数。
3. 有效计分题：`status` 为 `submitted`，四格分数都能解析成有限浮点数。四格都进入后续均值。`graph_failed` 或 `baseline_failed` 为真的题照常留在计分题里。
4. `status` 为 `submitted` 但分数不齐：不进均值，计入「已提交但缺分数」，失败标记仍计入失败次数。
5. `status` 为 `skipped`：不进均值。按 `skip_reason` 计数，空白原因记为 `(empty)`。
6. 其余 `status`：不进均值，计入「其他状态」。
7. 失败标记为真的写法：`1`、`true`、`True`、`yes`（大小写不敏感）。`0`、`false`、空字符串为假。
8. 计分参与者：至少一道有效计分题的 `participant_id`。报告开头的参与者数是这个人数。每人题数是该人的有效计分题数，报告最小与最大。各 phase 题数是有效计分题按 `phase` 的计数。
9. 另报：非练习行里出现过、但没有有效计分题的人数。

`rule_outcome` 非空时只接受 `graph`、`baseline`、`tie`、`both_bad`。空单元格用 `mgx.study.outcome.rule_outcome` 从四格分数重算（两边 UPA 都 ≤2 为 `both_bad`，否则先比 UPA，再比 UPC）。其他字符串保留原值，该题仍进入 UPA/UPC，不进入胜负比例，并在报告里计数。

题号对齐：`turn` 能解析成整数时用十进制整数字符串，否则用去掉空白的原文。编码表与评分表、RQ3 表都按 `(session_id, turn)` 对齐。

## 共用统计量

参与者层面的差先在人内对题求平均，再把每人一个数放进检验。每人等权。

### Wilcoxon

对人数为 \(n\) 的实数样本调用：

```python
scipy.stats.wilcoxon(values, alternative="two-sided", zero_method=ZERO_METHOD)
```

`ZERO_METHOD` 取 `inspect.signature(scipy.stats.wilcoxon).parameters["zero_method"].default`。本机是 `wilcox`：检验前丢掉 0。`method` 保持默认 `auto`。报告写明实际使用的 `zero_method`。

scipy 在双侧时返回的 `statistic` 是 \(\min(W_+, W_-)\)。报告同时给出 \(W_+\)、\(W_-\) 和这个 statistic。

非零差个数为 0 时不调用 `wilcoxon`。p、statistic、效应量留空，注明「没有非零差，Wilcoxon 未计算」。中位数和均值仍对含零的样本计算。\(n = 0\) 时中位数、均值也留空。

进入该检验的人数 \(n < 6\) 时照常计算，并在该结果下写：「参与者不足 6 人，Wilcoxon 的 p 值不能作推断。」零差的人算在 \(n\) 里。另报非零人数。预设 \(\alpha = 0.05\)，报告不另加星号。

中位数用 `numpy.median`（偶数个样本取中间两数的平均）。均值用算术平均。

### 匹配秩二列相关

与 `zero_method="wilcox"` 一致，先丢掉 0。对剩下的 \(d_i\) 取 \(|d_i|\) 的平均秩（`scipy.stats.rankdata(..., method="average")`），记 \(R_i\)。

\[
W_+ = \sum_{d_i>0} R_i, \quad W_- = \sum_{d_i<0} R_i, \quad r_{rb} = \frac{W_+ - W_-}{W_+ + W_-}
\]

有结时分母仍等于 \(n_{\text{nonzero}}(n_{\text{nonzero}}+1)/2\)。\(r_{rb} \in [-1, 1]\)。差定义为图谱减滑窗（RQ4 为 pattern 减 omniquery），正值表示图谱一侧的秩和更大。没有非零差时效应量留空。

已知例子：差为 \(1, -2, 3, 0, -1\)。非零绝对值的平均秩为 \(1.5, 3, 4, 1.5\)，\(W_+ = 5.5\)，\(W_- = 4.5\)，\(r_{rb} = 0.1\)。scipy 1.16.3 双侧 `zero_method="wilcox"` 的 statistic 为 4.5，p 为 1.0。

### Holm

只校正算得出 p 的检验，记为 \(m\)。p 按 \((p, \text{标签})\) 升序，标签用来固定并列时的顺序。第 \(i\) 个（从 1 计）校正后：

\[
p^{\mathrm{Holm}}_{(i)} = \min\left(1,\ \max_{j \le i}\ (m - j + 1)\, p_{(j)}\right)
\]

再映射回原标签。没有 p 的标签，校正值留空，不计入 \(m\)。

已知例子：`aggregation=0.01`、`knowledge=0.03`、`direct=0.04`。校正后为 0.03、0.06、0.06。

三个终点各自成一族，互不混合：ΔUPA 一族、ΔUPC 一族、胜率减负率一族。每一族只含 `direct`、`aggregation`、`knowledge`。`other` 做同样的参与者层面检验，不进入 Holm。

### Cohen's κ

两位编码者按 `(session_id, turn)` 取交集，类型为名义变量，不加权。

\[
p_o = \frac{n_{\text{agree}}}{n}, \quad
p_e = \sum_c \hat\pi_{1c}\hat\pi_{2c}, \quad
\kappa = \frac{p_o - p_e}{1 - p_e}
\]

\(p_e = 1\) 时 κ 留空。有 sklearn 时用 `sklearn.metrics.cohen_kappa_score(y1, y2, labels=排序后的并集)`，与上式一致；返回 NaN 时留空。没有 sklearn 时用上式。

已知例子：`(direct, direct, aggregation, knowledge, other)` 对 `(direct, aggregation, aggregation, knowledge, direct)`。\(p_o = 0.6\)，\(p_e = 0.28\)，\(\kappa = 4/9\)。

## RQ1

有效计分题全部进入。对参与者 \(p\)、题目 \(i\)：

\[
\Delta^{\mathrm{UPA}}_p = \frac{1}{n_p}\sum_i (\mathrm{UPA}^{\mathrm{graph}}_{pi} - \mathrm{UPA}^{\mathrm{baseline}}_{pi})
\]

ΔUPC 同式。对 \(\{\Delta^{\mathrm{UPA}}_p\}\) 做上面的 Wilcoxon，报告中位数、均值、\(r_{rb}\)。这是主终点。ΔUPC 用同一套输出，标为次要。

规则胜负。每人在 `rule_outcome` 属于四类的计分题上：

\[
\text{胜率}_p = \frac{\#\mathrm{graph}}{n^{\mathrm{out}}_p}, \quad
\text{负率}_p = \frac{\#\mathrm{baseline}}{n^{\mathrm{out}}_p}
\]

平、`both_bad` 同样以 \(n^{\mathrm{out}}_p\) 为分母。检验量是 \(\text{胜率}_p - \text{负率}_p\)。\(n^{\mathrm{out}}_p = 0\) 的人不进入这一检验，仍留在 ΔUPA / ΔUPC 里。报告每人四类计数和比例。

## 题级描述

每道有效计分题等权，不先按人平均。对应 OmniQuery 论文表 2、表 3 的口径，合成一张表，报告里拆成两段：

- 表 2 口径：两方法的平均 UPA、平均 UPC、准确率。准确率是 UPA ≥ 4 的题数除以该切片题数。
- 表 3 口径：`graph`、`baseline`、`tie`、`both_bad` 的题数除以该切片题数，报告为百分比。未知 `rule_outcome` 不计入这四格，分母仍是切片题数。

切片：

- 全部有效计分题。
- 按主编码者的 `type`：`direct`、`aggregation`、`knowledge`、`other`，以及没有标签的 `(unlabeled)`。没有编码文件时不做按题型的切片，报告说明。
- 按 `phase`：计分题里实际出现的每个 phase 一行（练习已排除，常见为 `prompt` 与 `free`）。

## RQ2

主编码者的选择：

1. 传了 `--primary-coder` 且该名字在编码表里：用它。另一位若存在，就是敏感性分析的编码者。
2. 只出现一位编码者：这位是主编码者。不做 κ，不做敏感性分析。
3. 恰好两位且未指定：按名字排序，第一位为主编码者，报告里写明这个选择。
4. 多于两位且指定了主编码者：其余按名字排序，第一位做敏感性分析，报告写明其余编码者未使用。
5. 多于两位且未指定，或指定的名字不在表里：报错退出。

某一类上，该参与者没有被标成这类的计分题，则这个人不进入该类。报告每类的有效人数和题数。计分题里主编码者没有标签的题数单独写出，这些题留在 RQ1。

三类各自做与 RQ1 相同的三项参与者层面检验，再按上一节分族做 Holm。`other` 只做检验，不校正。

敏感性分析：用第二位编码者的标签，把三类与 `other` 的参与者层面检验和 Holm 再做一次。κ 用两位的标签交集，包括 `other`。只被一位编码的题仍进入那位编码者自己的 RQ2。

## 题级敏感性模型

分析计划里的题级累积 logit 混合模型，statsmodels 没有对应实现。这里用两个 Python 模型代替，都标成探索性。长表用主编码者的题型。第二位编码者只重做上面的参与者层面检验，不重拟合这两个模型。

长表 `score_long.csv` 始终写出。每道有效计分题两行，每个方法一行。列：

`participant_id,session_id,question_id,turn,phase,method,upa,upc,question_type`

`question_id` 为 `{session_id}:{turn}`。`method` 为 `baseline` 或 `graph`。`question_type` 为主编码者的标签，没有则空。分数能写成整数时写成整数。

`importlib.util.find_spec("statsmodels")` 为空时不拟合。不写 `sensitivity_coefficients.csv`。报告写「未运行：缺 statsmodels」。长表仍然写出。

库存在时才 `import statsmodels.formula.api` 与 `statsmodels.miscmodels.ordinal_model.OrderedModel`。某个模型拟合抛错时，整份分析仍退出码 0：该模型的系数留空，`note` 为「拟合失败：」加异常原文，其余模型继续。

### 主敏感性：线性混合模型

`statsmodels` 的 `MixedLM`，经 `mixedlm` 公式接口，REML，优化器 `lbfgs`。UPA 与 UPC 各拟合一次，把 1–5 分当作连续结局。

参与者是随机截距。题目嵌在参与者内，写成 `vc_formula` 的方差成分：组是参与者，组内的题目指标共用一个方差。题目 id 全局唯一时仍然嵌套，因为每个题目只属于一个参与者。同一题的两行（两种方法）共用这个题目效应。

RQ1，结局换成 `upc` 时结构相同：

```python
mixedlm(
    "upa ~ method_graph",
    data,
    groups="participant_id",
    re_formula="1",
    vc_formula={"question": "0 + C(question_id)"},
).fit(reml=True, method="lbfgs", disp=False)
```

`method_graph` 为 1（graph）或 0（baseline），参照是 baseline。`0 + C(question_id)` 去掉方差成分里的总截距，避免和参与者截距叠在一起。

RQ2：只留 `question_type` 属于 `direct`、`aggregation`、`knowledge` 的行。参照题型按 `direct`、`aggregation`、`knowledge` 的顺序，取数据里第一个出现的。少于两个题型则不拟合，报告说明。公式：

```text
upa ~ method_graph * C(question_type, Treatment(reference=参照))
```

随机结构与 RQ1 相同。UPC 再拟合一次。`method_graph` 的系数是参照题型上图谱相对滑窗的均分差。交互项是其他题型相对参照题型的额外差。

固定效应报告系数、Wald 标准误（`bse_fe`）、\(z = \hat\beta / \mathrm{se}\)、双侧正态 p。另报参与者截距方差（`cov_re[0, 0]`）、题目方差成分（`vcomp[0]`）、残差方差（`scale`）和 `converged`。MixedLM 不做 Kenward–Roger 校正，p 值是大样本正态近似。

局限：分数是 5 级有序变量，正态线性模型是在原始分上的近似，链接函数仍是恒等的。题目方差可能估在 0 边界上。参与者很少时方差分量不稳定。

### 序数稳健性

`OrderedModel(..., distr="logit")`，比例优势模型。UPA、UPC 各拟合一次。自变量只有 `method_graph`，设计矩阵不含截距列，切点由模型估计。不放题型，因此它检查的是边际方法差，不检查方法×题型。优化器用 `bfgs`，`disp=False`。

标准误用按参与者聚类的稳健标准误。每人题量小，参与者固定效应会多出一批附带参数，并占用人内的方法对比。聚类标准误保留一个总体的方法系数，只把同一人的两行和多题当成相关。

参与者不少于 2 人时，协方差类型直接传给 `fit`，拟合后 `cov_type == "cluster"`，`bse` 就是聚类标准误，`se_type` 写 `cluster`：

```python
OrderedModel(outcome, exog[["method_graph"]], distr="logit").fit(
    method="bfgs",
    disp=False,
    cov_type="cluster",
    cov_kwds={"groups": participant_id},
)
```

参与者少于 2 人时不传 `cov_type`，`se_type` 写 `model`，`note` 写「聚类数少于 2，使用模型标准误」。

系数为正表示图谱一侧更倾向于更高的分数档。p 用双侧正态近似（\(z = \hat\beta / \mathrm{se}\)），不用簇数减一的 t。`OrderedModel` 的参数名里还有优化用的阈值增量（如 `1/2`）。这些不写入结果。写入的阈值是 `transform_threshold_params` 还原后的切点，去掉两端无穷，项名只有 `cut:低档|高档`。方法系数不参与这个变换。

局限：比例优势假设（各切点共享同一个方法系数）。题目相关只进了聚类标准误，没有题目随机效应。参与者少于 6 人时仍报告系数，并写明簇很少，聚类标准误不可靠。观察到的分数档少于模型所需档数时，拟合失败并记入 `note`。

## RQ3

只用 `rq3_questions.csv`，不回读评分表。有 `phase` 列时丢掉 `practice`。有 `status` 列时只留 `submitted`。

1. 引用时段覆盖。列齐 `participant_id`（没有则用 `session_id`）、`question_type`、`graph_cited_segments`、`baseline_cited_segments` 才做。只留 `question_type` 为 `aggregation` 的题。某一侧时段数为空的题丢掉，不把空当成 0。每人先对题求 `graph_cited_segments - baseline_cited_segments` 的平均，再对这组人均差做 Wilcoxon 与 \(r_{rb}\)。这是探索性检验。
2. 联想与质量。列齐 `question_type`、`has_unique_assoc_cited` 和四格分数才做。`has_unique_assoc_cited` 为 `1` / `true` / `yes` 的是「有」，`0` / `false` 是「无」，空的不进这两格。按题型（空标签记为 `(unlabeled)`）分层，报告有、无两组的题数、ΔUPA 与 ΔUPC 的均值和中位数。题等权。不做检验。
3. 回答字数。`graph_answer_chars`、`baseline_answer_chars` 能解析的行各自计算中位数，以及大于 150 的比例。缺一侧就只报另一侧。这一节用来看 150 字上限有没有被超过。

任一组列缺失时，报告写「跳过」并列出列名，不写该分析的 CSV。

## RQ4

`source` 为 `pattern` 或 `omniquery` 且 `score` 能解析的行进入分析。其他 `source` 计数后放在一边。

每人：

\[
\Delta_p = \overline{\mathrm{score}}_{\mathrm{pattern},p} - \overline{\mathrm{score}}_{\mathrm{omniquery},p}
\]

两边都至少有一条分才进入 Wilcoxon 与 \(r_{rb}\)。只有一侧的人数单独写出。报告中位数、均值、效应量。标为次要。

描述，不做检验：

- `source` 为 `pattern` 的行按 `subtype` 分组。至少包含 `stable`、`contextual`、`evolving` 中出现过的值；另外的 subtype 各自成行。
- 全部进入分析的行按 `source` × `time_quartile` 分组。空白四分位记为 `(empty)`。

每一格报告条数、人数、条级均值（每条等权）、人级均值（先每人平均，再对人平均）。人数是该格里至少有一条的参与者数。

## 报告

`analysis_report.md`，UTF-8，无 BOM。开头是样本：计分参与者数、每人有效题数的最小与最大、各 phase 的有效题数、练习行数、跳过题数及原因、两栏失败次数、已提交但缺分数的题数。

随后按 RQ1 主终点、ΔUPC、规则胜负、题级描述、RQ2（含 κ 与第二编码者）、题级敏感性模型、RQ3、RQ4 的顺序。未提供的输入写成一小节说明跳过。

结尾一节「分析层级」：

- 主终点：RQ1 参与者层面 ΔUPA 的 Wilcoxon。
- 次要：RQ1 的 ΔUPC；RQ1 的胜率减负率；RQ2 三类题上的 ΔUPA（Holm，主编码者）；RQ4 的 pattern 减 omniquery。
- 探索性：题级描述表；RQ2 的 ΔUPC、胜率减负率，以及 `other`；第二位编码者的 RQ2；线性混合模型与序数 logit；RQ3 的时段覆盖、联想分层和回答字数。

数值在报告里：均值、中位数、效应量三位小数；p 不小于 0.0001 时四位小数，否则科学计数法；百分比一位小数。CSV 里的浮点保留 6 位小数，空值留空单元格。CSV 为 UTF-8 带 BOM，换行 `\n`。

## 输出文件

| 文件 | 何时写出 |
| --- | --- |
| `analysis_report.md` | 始终 |
| `sample_overview.csv` | 始终。两列 `key,value` |
| `skip_reasons.csv` | 始终。`skip_reason,n`。没有跳过时只有表头 |
| `failure_counts.csv` | 始终。`side,n`。`side` 为 `graph` 与 `baseline`，计数范围是非练习且 `submitted` 的行 |
| `participant_deltas.csv` | 始终。每人一行 |
| `rq1_tests.csv` | 始终。三行终点 |
| `item_descriptives.csv` | 始终 |
| `rq2_tests.csv` | 有编码时。含 `coder_role` 为 `primary` 或 `secondary` |
| `kappa.csv` | 有两位编码者时 |
| `score_long.csv` | 始终。题级模型用的长表 |
| `sensitivity_coefficients.csv` | statsmodels 可用且至少尝试拟合一个模型时。库缺失时不写 |
| `rq3_segment_deltas.csv`、`rq3_segment_tests.csv` | 做了时段覆盖检验时 |
| `rq3_assoc_descriptives.csv` | 做了联想分层时 |
| `rq3_answer_length.csv` | 至少一侧字数可算时 |
| `rq4_participant_deltas.csv`、`rq4_tests.csv` | 有知识评分时 |
| `rq4_by_subtype.csv`、`rq4_by_time_quartile.csv` | 有知识评分时 |

`participant_deltas.csv` 列：`participant_id,n,delta_upa,delta_upc,n_graph,n_baseline,n_tie,n_both_bad,rate_graph,rate_baseline,rate_tie,rate_both_bad,win_minus_loss`。

`rq1_tests.csv` 与 RQ4、RQ3 时段检验共用列：`endpoint,n,n_zero,n_nonzero,median,mean,w_plus,w_minus,statistic,p,effect,zero_method,small_sample`。

`item_descriptives.csv` 列：`slice,level,n,graph_upa_mean,baseline_upa_mean,graph_upc_mean,baseline_upc_mean,graph_acc,baseline_acc,pct_graph,pct_baseline,pct_tie,pct_both_bad`。`slice` 为 `all`、`question_type` 或 `phase`。`graph_acc` 是 0 到 1 的比例。`pct_*` 是 0 到 100 的百分比。

`rq2_tests.csv` 在检验列之前加 `coder,coder_role,question_type`，并加 `p_holm`。

`kappa.csv` 列：`coder_a,coder_b,n,n_agree,p_o,p_e,kappa`。`coder_a` 是主编码者。

`sensitivity_coefficients.csv` 列：`model,outcome,term,coef,se,z,p,participant_var,question_var,residual_var,converged,se_type,n_obs,n_participants,n_questions,reference,note`。`model` 为 `mixedlm_rq1`、`mixedlm_rq2` 或 `ordinal`。方差三列只在混合模型上有值。拟合失败的行只填 `model`、`outcome`、`note`。

`sample_overview.csv` 的 key 至少包括：`n_participants`、`n_sessions`、`n_scored`、`questions_per_participant_min`、`questions_per_participant_max`、`n_practice_rows`、`n_skipped`、`n_submitted_missing_scores`、`n_other_status`、`n_participants_without_scores`、`n_unknown_outcome`、`n_id_from_session`，以及每个计分 phase 的 `phase:<name>`。

## 边界

- 同一参与者多个 session：题池合并，人仍是一个。
- 评分表里重复的 `(session_id, turn)` 都保留，各自计分。
- 编码表里有、评分表里没有的键：计数为未使用，不造题。
- 分数超出 1–5：仍按原数进入均值和准确率，报告写出越界题数。
- 全员差为 0：均值和中位数为 0，检验留空并写「没有非零差，Wilcoxon 未计算」。
- RQ3 的布尔列与失败列接受 `0`/`1` 和 `true`/`false`。时段差与字数只在单元格能解析成有限数时使用。

## 测试

`tests/test_study_analysis.py` 用 `tmp_path` 写 CSV，不写 `data/`。覆盖：参与者层面平均差；上面的 Wilcoxon 与 \(r_{rb}\) 已知例子；胜率、负率、平、`both_bad`；准确率；Holm 已知例子；κ 已知例子；某人缺某类题时该类不含此人；练习行排除；跳过原因与失败计数，且失败题仍在均值里；RQ4 平均差；`use_statsmodels=False` 时写出 `score_long.csv`、不写 `sensitivity_coefficients.csv`，报告含「未运行：缺 statsmodels」；报告文件含样本、主终点和「分析层级」。statsmodels 可导入时，用至少两名参与者的小数据拟合序数模型，`method_graph` 行的 `se_type` 为 `cluster`；环境里没有 statsmodels 时该测试跳过。

# 生成器管理

在仓库根目录运行以下命令。目录按产物分组，覆盖玩法生成、实例创建、预设目录编制与素材工具。每项都有稳定编号、所属玩法、输入、产物、实现入口和验收测试。[生成器目录](../tools/generator_catalog.json)

| 操作 | 命令 |
| --- | --- |
| 列出全部条目 | `python tools/generators.py list` |
| 筛选装备、炼制与奖励 | `python tools/generators.py list --group 装备、炼制与奖励` |
| 查看一项的源码与用例 | `python tools/generators.py show formation.design` |
| 校验全部登记及源码引用 | `python tools/generators.py check` |
| 验证指定玩法 | `python tools/generators.py verify trait.technique trait.engraving` |
| 逐项运行并保存验收记录 | `python tools/generators.py verify --report build/generator-verification.json` |

验收工具使用项目的 pytest 环境。一次运行会合并共享用例；每项列出的测试及其参数组合都须完成准备、执行与清理并通过。报告按稳定编号给出实际运行的测试 ID 和各阶段结果。美术及内容编制用例使用临时目录或检查已有产物，可在源码工作区执行。

若 pytest 的筛选设置排除了某个参数组合，报告会把该组合标为 `deselected`，对应生成器验收失败。自动化读取 `verification_exit` 可取得整次验收的退出码。`pytest_exit` 单独记录测试框架的退出码。

归墟的两支历史编制脚本分别覆盖人界、灵界的初始目录和后续四界扩展。验收在临时目录重建这六界，并另行核对游戏现用的十一界内容。

## 增加或修改条目

编辑目录中的一条记录。`entries` 使用仓库相对路径，Python 函数用 `文件.py:函数名`，脚本和前端资源可登记文件入口。`tests` 使用完整 pytest 测试节点，例如 `tests/test_doctrines.py::test_generated_catalog_counts_identity_and_calibration`。节点可以指向参数化测试，验收时展开全部参数。运行 `check` 和该编号的 `verify` 即可复查修改。

`revision` 记录该条目输入或产物约定的修订。游戏版本、存档结构和各算法原有的种子版本沿用各自的定义。移动实现时保留种子标签、抽取顺序、原件编号及定义表的资源键。更改生成规则时应同步核对已冻结的功法、物品和战斗快照能否按原规则读取。

## 运行边界

游戏从具体模块直接调用算法。纯生成模块位于 [generators](../cultivation_life/generators/__init__.py)，接收种子、来源、合法候选或战力基准；玩法模块负责检查资格、选择当前资料和写入既有权威状态。试炼遗宝通过原入账入口授予，商盟阵图经原阵法公式评估，特质仍通过原修行及战斗入口生效。目录和验收工具只在开发时读取。

功法特质、铭纹、异闻、试炼遗宝与商盟阵图有提取前的固定输入对照，保存了源码基线 `3939ffb5` 的输出摘要。已有调用方可继续使用原函数入口。[回归用例](../tests/test_generator_catalog.py)

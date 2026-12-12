# 新手百科维护说明

玩家从「设置 → 新手百科与修行指南」进入百科。输入关键词可以检索标题和正文，选择分类可缩小范围。32 步修行实践教程另有进度记录。

## 常用问题

| 玩家想查什么 | 检索词 | 规则来源 |
| --- | --- | --- |
| 同一招能否打出各属性的最高伤害 | 每百点伤害 | [属性计算](../cultivation_life/combat_attributes.py) |
| 洗去特质后怎样重新获得 | 功法特质、法宝器纹 | [参悟与重炼](../cultivation_life/system/trait_study.py) |
| 为什么同伴的战力估计变了 | 识破修为 | [修为显示](../cultivation_life/system/npc_concealment.py)、[同行名册](../cultivation_life/engine/presentation/character.py) |
| 族人收到遗宝后战力为何没变 | 遗宝的共鸣 | [共鸣规则](../cultivation_life/rules.py)、[赠装结算](../cultivation_life/system/npc_development/service.py) |
| 如何选择专修和准备材料 | 瑶池西望、五光坛备料 | [瑶池专修](../cultivation_life/system/yaochi_westward.py) |

## 添加条目

[章节内容](../web/handbook-content.js)按章节编号、分类、标题、导语和小节组织。[教程界面](../web/tutorial.js)负责检索、分类、表格和展开状态。保留已有章节编号和入门十课的顺序。新增专题使用独立编号。

先写玩家能找到的入口，再说明资格、所需资源、耗时和后果。用界面上的名称。遇到限制时，说明当前缺什么、去哪里补齐。涉及消耗、覆盖或死亡风险时，直接写清结果。

扩展章节按 `/api/config` 中 `extensions[].status === 'loaded'` 判断本次加载状态。设置中的待重启选项在重启后生效。切换角色后，按道途、境界、所在界面和人物资格重新筛选。修罗专题依赖修罗玩法的开放状态。瑶池西望的专修细节只向身处仙界的真仙及以上道修展示。

## 核对代码来源

| 说明 | 当前依据 |
| --- | --- |
| 世界等级、普通下界压制、妖界通道例外、时间单位 | `content/world.json` 的 `world_profiles`、`world_transition_routes`、`time_units` |
| 人界各道途目的地 | `engine/world/npcs.py::_ascension_destination`、`engine/__init__.py::_ascension_destination` |
| 魔界通道门槛、九重飞升、离界关系清理 | `engine/actions/world_travel.py`、`system/demonic_system.py` |
| 三关钥匙、85% 气血、1.40 战力倍率 | `content/story_chain_events.json` 的三个 `EVT_SPIRIT_CROSSING`；`engine/events/effects.py` 的属性判定 |
| 血脉启停与大乘妖修祖路 | `engine/progression/breakthroughs.py::_manual_breakthrough_kind`、`system/monster_bloodline_system.py` |
| 鬼修本体上行与 DLC 魂蚀 | `system/realm_ascension.py`、`system/ghost/progression.py`、`system/ghost_resources.py` |
| 佛修分流、业力与愿力 | `system/buddhist/assembly.py`、`system/buddhist_system.py`、`system/buddhist_wish.py`、`dlc/buddhist-dharma/content/buddhist_way.json` |
| 商盟范围、晋升、通道、情报与成品 | `system/merchant_system.py`、`system/merchant_execution_system.py`、`system/merchant_commission_system.py` |
| 家族灌顶、内政与同界收益 | `system/family_system.py`、`system/intrigue/governance.py` |
| 仙界进阶与材料购买 | `system/immortal_cultivation.py`、`system/immortal_body_system.py`、`system/doctrine/`、`content/doctrines.json` |
| 归墟索宝与临时队友 | `system/guixu/` |
| 九类材料、诸界物产与有限配方 | `economy_content.py`、`economy_metadata.py` |
| 修士需求、延寿与产业经营 | `system/economy/basket_consumption.py`、`system/economy/organization_consumption.py`、`system/economy/enterprise_operations.py`、`system/economy/estate_management.py` |
| 战争参与范围与军需替代 | `system/economy/war_assets.py`、`system/economy/war_finance.py`，以及 [军需规则](war-logistics.md) |

表中 Python 路径相对 `cultivation_life/`。更新规则时，核对结算代码、按钮名称和页面提示。

妖界与幻冥界同为二级。人界到魔界属于同级平移。妖修从大乘经祖路飞升幽冥界需要血脉扩展。轮回界上行属于本体，主动轮回需要鬼修扩展。佛修分流比较四气经验，涅槃只提升本境界内的一层，最高适用到大乘。

## 验收

- `python tests/browser_handbook_revision.py` 在两套配色、桌面和手机布局下检索 18 个本体章节，检查著经立道的加载条件和阅读前后的存档内容。
- `python scripts/verify_handbook_ui.py` 比对官方扩展清单，遍历十二个 DLC 的 4,096 种组合，检查加载失败、待重启、角色条件、分类搜索、经济表格及横竖屏布局。
- `python scripts/verify_tutorial_ui.py` 点击完整 32 步操作，核对拜师与谢绝两条路径、暂停续接、读档和耗时。
- 后端测试见 [教程](../tests/test_tutorial.py) 与 [实践引导](../tests/test_tutorial_walkthrough.py)。

经济条目用原料、成品、资粮、掌柜和军需等名称，列明供需、品阶、产权与费用。元婴与化神修士仍有延寿需求，炼虚起寿元无上限。各界最长行动单位均为一百年。

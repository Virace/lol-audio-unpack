# 音频查找指南

打开「实体总览」，**左侧选英雄或地图，右侧点「事件」**，把表里的关键词填进右侧搜索框。
一次搜一个词，英文不分大小写。展开事件，点播放按钮试听。

| 想找的声音 | 左侧选哪里 | 先试试 |
| --- | --- | --- |
| [冰雪节峡谷 BGM](#winter-rift) | 地图 → 召唤师峡谷（11） | `WinterRift` |
| [峡谷音乐、雨声、野区环境音](#rift) | 地图 → 召唤师峡谷（11） | `mus:`、`Ocean_Rain` |
| [一血、五杀、推塔播报](#announcer) | 地图 → 召唤师峡谷（11） | `vo:FirstBlood`、`PentaKill` |
| [大乱斗音乐、商店老板、魄罗](#aram) | 地图 → 搜 ID `12` | `mus_map12`、`Shopkeeper` |
| [心之钢、金身等装备音效](#items) | 地图 → 常规（0） | `3084_hit`、`ZhonyasHourglass` |
| [信号、表情、召唤师技能、防御塔](#common) | 地图 → 常规（0） | `Pings`、`SummonerFlash_OnCast` |
| [英雄台词、互动、技能](#champions) | 英雄 → 选对应英雄 | `vo:Laugh`、`FirstEncounter` |
| [选人、禁用语音](#champions) | 英雄 → 选对应英雄 | 切到「全部音频」搜 `lobby` |

**冒号也要复制。** 在「事件」里输入 `mus:` 看音乐分组，`vo:` 看语音分组，`sfx:` 看音效分组。
用英文冒号，后面可以接关键词。例如 `vo:Laugh` 用来找英雄的笑声。

第一次使用时，先按[界面使用说明](usage.md#创建任务)创建任务。找音乐或音效记得把「仅 VO」改成「全部类型」。
地图 11、12 和英雄的例子取自 16.5，常规地图的例子取自 16.19。不同版本、模式和皮肤收录的声音会有差异。

<a id="winter-rift"></a>

## 冰雪节峡谷的背景音乐怎么找？

1. 打开「执行中心」，地图选「指定 ID」，填 `0,11`。这样能同时查到公共音效和峡谷专属音频。
2. 音频范围选「全部类型」，勾选「音频解包」和「事件映射」，创建并确认任务。
3. 完成后到「实体总览」→「地图」→「召唤师峡谷（11）」，在右侧「事件」里搜 `WinterRift`。
4. 想找对局里听到的音乐，先展开带 `phase_select_WinterRift` 的事件逐条试听。
   想找结算音乐，分别看带 `victory`（胜利）或 `defeat`（失败）的事件。

16.5 的 `Play_mus_map11_phase_select_WinterRift` 关联了 5 个音频 ID，第一段听起来不对可以继续往下听。
如果你的版本搜不到 `WinterRift`，试试 `mus:` 看看还有哪些音乐分组。

<a id="rift"></a>

## 召唤师峡谷的音乐和环境音

| 想找什么 | 在地图 11 的「事件」里搜 |
| --- | --- |
| 常规峡谷背景音乐 | `map11_phase_select_base` |
| 赛季音乐、不同地点的音乐 | `mus:SEASONAL`、`location_jungle`、`location_baron` |
| 胜利、失败音乐 | `mus:victory`、`mus:defeat` |
| 冰面开裂、海洋峡谷的雨声 | `IceCracks`、`Ocean_Rain` |
| 男爵坑、草丛移动、鸟叫、蛙鸣 | `baronpit`、`Brush_movement`、`birdcalls`、`Emitter_frog` |
| 野区植物 | `JunglePlants` |

**开局在泉水听到的活动音乐**也可以到常规（0）搜 `mus_map11`。例如 K/DA 搜 `KDA2020_spawn`，
星之守护者搜 `starguardian`。

<a id="announcer"></a>

## 击杀和系统播报

在地图 11 搜 `Announcer` 可以浏览播报。只想听某一种时，用下面的词缩小范围。

| 想找什么 | 关键词 |
| --- | --- |
| 开局提示、出兵 | `StartGameMessage`、`MinionSpawn` |
| 第一滴血、终结、团灭 | `vo:FirstBlood`、`vo:Shutdown`、`vo:Ace` |
| 双杀、三杀、四杀、五杀 | `DoubleKill`、`TripleKill`、`QuadraKill`、`PentaKill` |
| 防御塔被摧毁、基地被攻击 | `TurretLost`、`NexusUnderAttack` |
| 胜利、失败播报 | `vo:Victory`、`vo:Defeat` |

例如搜五杀时，`PentaKillYouYourTeam` 指向自己，`PentaKillHeroYourTeam` 指向己方英雄，
`PentaKillHeroEnemyTeam` 指向敌方英雄。想听英雄拿到五杀时自己说的话，切到那个英雄搜 `Penta`。

<a id="aram"></a>

## 极地大乱斗

在执行中心处理地图 `0,12`。地图 12 的显示名称可能是「随机地图」，可以直接按 ID 找。

| 想找什么 | 选哪张地图 | 关键词 |
| --- | --- | --- |
| 嚎哭深渊背景音乐、比尔吉沃特音乐 | 12 | `mus_map12_phase_select`、`mus:Bilgewater` |
| 商店老板语音 | 12 | `vo:Shopkeeper` |
| 魄罗跳跃、爆炸 | 12 | `poro_base_jump`、`poro_explosion` |
| 海克斯飞门进入、落地 | 12 | `Hexgate_Enter`、`Hexgate_Land` |
| 扔雪球、雪球命中 | 0 | `SummonerSnowball_OnCast`、`SummonerSnowball_hit` |

<a id="items"></a>

## 装备音效

先解包常规地图（0）并生成事件映射。在「装备查询」选游戏模式，输入装备中文名，点击装备卡片，
软件会跳到常规地图，自动用装备 ID 搜索。

- **心之钢**搜 `3084`。找敲下去的那一声，先听 `3084_hit`。想听叠层相关的声音，搜 `3084_stack`。
- **中娅沙漏**（金身）可以直接搜 `ZhonyasHourglass`。有些事件用的是英文名，搜数字可能找不到。

<a id="common"></a>

## 信号、表情和公共音效

在常规（0）搜 `Turret_Destroyed` 找防御塔倒塌的声音。想听塔被摧毁时的播报，去地图 11 搜 `TurretLost`。

| 想找什么 | 关键词 |
| --- | --- |
| 问号（敌人消失）、危险、正在路上 | `Pings_MIA`、`Pings_Danger`、`Pings_OnMyWay` |
| 商店购买、出售，技能冷却中 | `Store_Buy`、`Store_Sell`、`SpellFail_Cooldown` |
| 表情、小蜜蜂、企鹅 | `Emotes`、`Emotes_Bee`、`Pengu` |
| 闪现、传送 | `SummonerFlash_OnCast`、`SummonerTeleport_buffactivate` |
| 惩戒、治疗 | `SummonerSmite_OnHit`、`SummonerHeal_OnCast` |
| 回城、回到泉水 | `Recall_Shared`、`Recall_return` |
| 防御塔锁定警告、攻击命中 | `Turret_targetingwarning`、`TurretBasicAttack_hit` |

<a id="champions"></a>

## 英雄语音和技能音效

先在左侧选英雄，搜索后展开对应皮肤。部分皮肤共用语音，找不到时也看看基础皮肤。

| 想找什么 | 关键词 |
| --- | --- |
| 笑声、嘲讽、讲笑话 | `vo:Laugh`、`vo:Taunt`、`vo:Joke` |
| 移动、首次移动、攻击时说的话 | `vo:Move`、`Move2DFirst`、`vo:Attack2D` |
| 回城、死亡、复活语音 | `vo:Recall`、`vo:Death`、`vo:Respawn` |
| 初次相遇、击杀互动 | `FirstEncounter`、`vo:Kill` |
| 普攻、暴击音效 | `sfx:BasicAttack`、`sfx:CritAttack` |
| 施放、弹道发出、命中 | `OnCast`、`MissileLaunch`、`OnHit` |

**想听阿狸遇见亚索时说什么？** 左侧选阿狸，搜 `Yasuo`，优先听带 `FirstEncounter` 的事件。
带 `Kill` 的是另一组互动。想找亚索的回应，就换到亚索那边查。

**想单独找阿狸 Q 技能回程的声音？** 搜 `sfx:AhriQ`，再用 `AhriQReturn` 缩小范围。
同一个技能可能分别有施放、飞行和命中的声音。

**选人和禁用语音**在「全部音频」里搜 `lobby`。选用语音是 `choose.ogg`，禁用语音是 `ban.ogg`，
选人音效是 `sfx.ogg`。解包英雄时需开启「附加大厅音频」。

## 搜不到时怎么换词

- **搜中文台词没结果。** 「事件」匹配事件名片段或音频 ID。记得触发场景就搜动作，记得互动对象就搜英雄英文名。
- **加了冒号反而没结果。** 英文冒号前的词限定事件分组。比如 `mus:` 匹配 `MUS_Map11`，
  `vo:Laugh` 在语音分组里找笑声。心之钢的分组叫 `ITEMS_Global`，用 `items:3084` 或直接搜 `3084`。
  去掉前缀能搜到更多分组。
- **只有音频，没有事件。** 切到「全部音频」，按文件 ID、相对路径或类型搜，例如搜 `MUSIC` 找音乐。
  要按事件查找，需为同一版本和语言生成事件映射。活动已结束时，也可以查找自己在活动期间保存的音频。

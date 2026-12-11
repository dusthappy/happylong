---
description: happlylong(hy) 个人多项目产研工作台全局代理规范
alwaysApply: true
---

# happlylong 代理行为规范

> **版本**: 0.1.2 | **更新**: 2026-12-11
> happlylong（缩写 **hy**）是服务于 `workspace/` 下多个个人项目的产研工作台。
> 设计基调：**单轨轻链路、零平台镜像、工具即真相**。

---

## 一、核心模型（先懂这个再看约束）

```
happlylong/                     ← 框架根（本文件所在目录）
├── happlylong.py / .bat        ← 唯一工具：骨架/软链/原型/看板/迭代/会话/体检/语言
├── CLAUDE.md                   ← Claude Code 接入口（@AGENTS.md 引用，安装产物）
├── .agents/skills/hy-*/        ← 已安装技能（当前语言集，安装产物）
├── .hy/                        ← 配置、会话、模板、语言源
│   ├── config.yaml             ← 约定值（ID 格式/阶段/角色/质量线）
│   ├── session/                ← 本机会话状态（整目录不入库）
│   │   ├── bindings/{hash}.yaml ← 每个代理会话各自的迭代绑定
│   │   ├── current.yaml        ← 旧版遗留（仅人工迁移，运行时不自动读取）
│   │   └── prefs.yaml          ← 指令语言偏好
│   └── i18n/{zh,en}/           ← 语言源（skills/ + AGENTS.md + templates/）
├── shared/                     ← 跨项目通用规范（通用/TS/Go/Rust/安全/测试/Git，随仓库发布）
└── workspace/                  ← 本机业务区（含个人内容，整目录不入库）
    ├── _index.yaml             ← 项目注册表
    ├── dashboard.html         ← 全局项目看板（按需生成，不入库）
    └── {project}/              ← 业务项目位
        ├── profile.yaml        ← 仓库登记（role/shared/backend_apps/desc/langs/pending）
        ├── code_lib/{repo} →   ← 真实代码库的软链（改动落码的地方）
        ├── knowledge/{repo}/   ← 知识库（overview/api/data/changelog，/hy-knowledge 维护）
        ├── prototype/          ← 跨迭代产品原型（入口/元数据/来源/验证；不等于业务交付）
        └── iterations/{id}/    ← 迭代产物（prd/contract/plan/smoke/implementation/attach）
```

**迭代 ID**：`{YYMMDD}-{type}-{slug}`，type ∈ feat|fix|refactor|doc|chore。
**三阶段状态机**（SSOT 在迭代 `_index.yaml → stages`）：`prd → dev → smoke`；契约闭合状态另记 `_index.yaml → contract` 字段（`/hy-req` 内闭合，dev 阶段 0 兜底）。
**仓库开发顺序**：backend/service 角色仓先，其余按 profile 声明序；共享后端/服务层仓（如 shared_be）按 `backend_apps.{name}.paths` 路由到子项目目录。

## 二、Skill 体系（全部 hy- 前缀）

| 能力 | 触发 | 说明 |
|------|------|------|
| 元规范 | `/hy-spec` | P0/P1 约束 + 执行生命周期 + 输出质量（每次对话应知） |
| 导航 | `/hy-guide` | 框架地图与链路导航 |
| 职责链 | `/hy-roles` | PM/架构师/开发者三人格合一（澄清/把关/守护），只评审不落盘 |
| 项目/软链/原型 | `/hy-project` | 新项目登记、软链三模式、原型目录、pending 补链 |
| 全局项目看板 | `/hy-dashboard` | 刷新所有项目的仓库分工、迭代与状态，直接打开单份 HTML；左侧目录可按最后会话时间或迭代数量排序，项目名旁标出 Git |
| 开迭代+PRD | `/hy-req --project X --title T` | 显式 `--title` 必定新建并绑定；无 title 时按会话状态续填/修订，未绑定则 Ask-First 绑定已有或创建新迭代 |
| 开发 | `/hy-dev` | 四阶段状态机（契约兜底→计划→实现→自检）+ 仓间自动串联 |
| 修复 | `/hy-fix` | 系统化缺陷修复（fix-*.md 留痕） |
| 复检 | `/hy-review` | 独立重检/CR（review.md 结论） |
| 冒烟 | `/hy-test` | smoke.md（AC↔结果↔证据），fail 回 /hy-fix |
| 知识库 | `/hy-knowledge` | 代码注入（bootstrap 冷启动）+ 迭代变动沉淀（iteration） |

**跨 Agent 会话隔离**：每个代理会话只绑定一个迭代，并且该绑定必须显式归属唯一的 `workspace/{project}`。active 与 previous 记录都必须包含 `project`、`iteration_id`、`iteration_path`，其中路径只能是 `workspace/{project}/iterations/{iteration_id}`；工具在读写边界 fail closed 校验，禁止只凭迭代 ID、最近记录或 cwd 推断 workspace。身份优先级为命令前置 `--session-id` → `HY_SESSION_ID` → Cursor 适配器 `CURSOR_CONVERSATION_ID` → Codex 适配器 `CODEX_THREAD_ID`；所有入口对同一个原始 ID 计算相同的带命名空间 SHA-256 摘要，原始 ID 不落盘。Cursor Agent 注入的 `CURSOR_CONVERSATION_ID` 与该聊天的 `conversation_id` 相同，同一条聊天在后续轮次和上下文压缩后保持不变；Codex 注入 `CODEX_THREAD_ID`。空白值跳过，取优先级中第一个非空值。其他 Agent 必须在会话启动环境注入稳定且唯一的 `HY_SESSION_ID`，并在上下文压缩、进程续跑期间保持不变；跨 Agent 交接同一逻辑会话时双方使用同一 ID，但同一时刻只允许一个写入者，真正并行必须使用不同 ID。执行 hy 命令前先 `session show` 核对 `session_scope.fingerprint`：与其他并行会话相同即已串线，必须立即换用独立 ID；任何具名共享 ID（如主会话线 ID）同一时刻只归一个会话使用，禁止第二个会话复用。支持 SessionStart hook 的平台（如 ZCode）应在工作台配置 hook，把 `${CLAUDE_SESSION_ID}` 经 additionalContext 注入为每会话唯一的 `--session-id hy-<CLAUDE_SESSION_ID>`，从供给侧避免共享 ID 串线。没有可信 ID 时绑定相关命令必须 fail closed，禁止读取或写入共享 `.hy/session/current.yaml`。

**未绑定会话入口门禁（执行型请求）**：首次收到会推进需求、开发、修复、复检、冒烟或 iteration 沉淀的 `/hy-*` 或自然语言请求时，先运行 `python3 happlylong.py session show`。纯问答、`/hy-spec`、`/hy-guide`、`/hy-roles`、项目/软链接入、原型目录初始化/查看、全局项目看板、框架诊断、框架源码维护与开源/发版准备，以及 `/hy-knowledge bootstrap` 不要求业务迭代绑定。稳定身份存在但结构化结果为 `active: false`（`entry_gate.policy: ask_first_bind_or_create`）时：

1. **仅 `/hy-req` 显式带 `--title` 例外**：它就是“新 PRD”信号，不询问绑定已有还是新建；补齐/确认 `project` 后立即创建并绑定新迭代。即使当前已有绑定，也必须新开迭代，旧绑定进入 `previous`。
2. 其余执行型请求先运行 `iter list` 展示候选，再 Ask-First 让用户选择 **绑定已有迭代** 或 **创建新迭代**；优先使用宿主提供的结构化提问/选择 UI，无此能力时用等价的明确问题。可基于原始意图标推荐项，但禁止代选。
3. 选择绑定：缺什么只追问 project/iteration ID，执行 `session set` 并用 `session show` 验证后，恢复原始请求。选择新建：补齐 project/title/type/需求正文，转 `/hy-req` 闭合 PRD，再按原始请求和阶段前置继续。
4. 用户给出的项目/迭代无效或信息仍不足时，保持门禁、不产生迭代产物、不改 `code_lib/`，重新展示有效候选并继续 Ask-First；用户明确取消则结束。

**迭代定位顺序**：显式 `--project + --iteration-id` > 当前会话绑定；`--project` 单独出现时只能与当前会话已绑定项目一致，禁止通过项目级共享指针跨会话猜测迭代。

**项目级产品原型**：`workspace/{project}/prototype/` 与 `iterations/` 平级，用于跨迭代页面和交互演示；`project new` 自动建骨架，存量项目用 `prototype init {project}` 补齐，`prototype show {project}` 校验并展示元数据。`_index.yaml` 记录入口、`planned/draft/ready` 状态与同项目 `source_iterations`；README 记录来源路线图/PRD/覆盖表、版本范围、模拟服务与验证证据。原型不替代需求或契约，不改变会话绑定，不据此回写迭代 `prd/dev/smoke` 或勾选业务 AC；`ready` 仅指原型可评审。单迭代截图/评审快照仍放该迭代 `attach/`，链接项目原型，不复制第二套。

**原型直接预览**：`prototype preview {project}` 返回本地入口，`prototype preview {project} --open` 通过系统默认浏览器打开文件 URI，均不启动服务。`show` 展示 `preview_mode: file` 和 `entry_uri`；schema 1 旧清单未填写 `preview_mode` 时按 `file` 处理，入口限 `.html`/`.htm`。原型必须可在浏览器直接打开本地 HTML（`file://`），使用相对 CSS、经典脚本、媒体路径或内联资源；不得要求用户先运行 Node/npm、服务或构建。演示数据放在本地经典脚本或 HTML 内，不依赖本地 JSON 的 `fetch`、ES module、CDN 或 service worker。浏览器若限制文件页存储，需显示仅当前页有效的状态并提供导出，不能自动迁移旧 HTTP 来源的数据。标为 `ready` 前须实际以 `file://` 打开并验证关键交互、资源和存储退化，静态元数据检查不能替代运行验证。

**全局项目看板**：`/hy-dashboard` 通过 `python3 happlylong.py dashboard` 读取项目注册表、仓库登记与迭代状态，在 `workspace/dashboard.html` 生成或刷新同一份快照。HTML 可直接离线打开，加 `--open` 可在系统默认浏览器打开。左侧项目目录默认按最后会话时间排序，可在目录上方切换为按迭代数量排序，选择只在当前页面有效；最后会话时间取「会话最近一次绑定到该项目的时间」与「该项目迭代最近一次更新时间」中较晚的一个，由看板只读会话绑定得出。仓库目录下有 `.git` 即视为已纳入 Git，看板只看这一处、不调用 git；左侧项目名旁用图标标记，右侧项目名后与仓库清单里也标出，只有部分仓库纳入时写明比例。看板只读不写：读取业务数据、会话绑定与仓库目录下的 `.git`，不改变会话绑定、迭代状态或仓库。

**指令语言**：Skill 源在 `.hy/i18n/{zh,en}/skills/`；`.agents/skills/` 与本文件为安装产物，由 `python3 happlylong.py lang zh|en` 切换（首次 `init` 按系统 locale 探测一次并固定）。修改指令请改对应语言源后重跑切换命令。

## 三、P0 红线（违反即中止）

**安全**：禁止硬编码凭据（密码/Key/Token）；禁止 SQL 拼接（一律参数化）；每个端点必须校验权限；禁止裸 `except`（异常必须处理或留日志）。

**业务**：
- **无 PRD 禁改码**：`stages.prd ≠ done` 时禁止改动 `code_lib/`（P0，bug 热修也须先补 PRD 或征得明确许可）。
- **删数据先快照**：任何删除数据/文件的操作先记录删除前状态。
- **禁止自动 git 提交**：未经用户明确要求，不执行 `git add/commit/push`；工作区改动留给用户审阅。
- **产物路径唯一**：迭代产物只落 `workspace/{project}/iterations/{id}/`；跨迭代产品原型及其说明、素材和验证证据只落 `workspace/{project}/prototype/`。原型引用来源迭代，不取代其中的 PRD、契约或验收记录。框架指令源与模板落 `.hy/`，安装产物落根 `AGENTS.md`/`CLAUDE.md` 与 `.agents/`；框架工具、测试、通用规范和文档保留各自既有路径。禁止在框架外乱放。
- **会话身份不可猜测**：绑定相关操作缺少可信会话 ID 时必须中止；禁止按 cwd、进程号、终端、最近迭代或共享 `current.yaml` 猜测。
- **绑定必须指明 workspace**：active/previous 绑定均须显式携带合法 `project`，且路径严格匹配 `workspace/{project}/iterations/{iteration_id}`；字段缺失或路径不一致即中止。
- **未绑定禁执行**：除 `/hy-req --title` 明确新建外，执行型请求必须先完成“绑定已有 / 创建新迭代”的 Ask-First 门禁；用户选择前禁止写迭代产物或业务代码。

## 四、P1 硬约束

- 使用本地常驻 Docker 依赖前读 `shared/compose-environment.md`：配置放在当前项目的后端目录，已有 Compose 配置则增补缺项。先给用户审阅文件路径、具体 YAML/差异及操作，明确批准后才写入和执行各自获准的动作。相同环境、配置与范围沿用确认，固定命名并复用容器。
- 路径一律 `pathlib.Path`（工具脚本）；禁止依赖 cwd，用框架根锚定。
- 禁止 `except: pass`；禁止裸 `raise`，用自定义异常。
- 输出禁止占位符残留（TODO/待补充/TBD/FIXME）；文档变更必须更新修订历史。
- 代码规范按语言加载：`shared/standards/{typescript,go,rust}.md` + `coding-standards.md`（通用与 Git）；安全/测试另见 `security-rules.md`、`testing-standards.md`。
- 跨平台接入：AGENTS.md 即跨平台开放标准（本文件与 `CLAUDE.md`、`.agents/skills/` 均为 `init`/`lang` 生成的**本机安装产物**，语言源在 `.hy/i18n/{lang}/`）；Claude Code 自动读根 `CLAUDE.md`（内容为 `@AGENTS.md` 引用），如需 `/hy-*` 技能可自建 `.claude/skills` 软链（`mkdir -p .claude && ln -s ../.agents/skills .claude/skills`），框架不维护镜像目录。

## 五、Skill 执行生命周期

```
触发 → 身份检查（稳定会话 ID）→ 会话门禁（未绑定则 Ask-First 绑定/新建；hy-req --title 直接新建）
     → 上下文收集（用 happlylong.py session show 解析绑定，再读迭代 _index.yaml + profile.yaml）
     → 检查点（前置条件校验，不满足给明确指引）
     → 执行（状态机推进，产物落迭代目录）
     → 质量验证（占位符/完整性/路径正确）
     → 提交（回写 stages，输出 Next Steps）
```

**Ask-First 原则**：只有「拿不准的决策」才停下来问（给问题+选项+推荐项）；常规推进一律自动连续执行，一次请求能走多远走多远。

## 六、质量分级

A（全维度达标）｜B（P0 达标有小瑕疵）｜C（最低可交付）→ 通过；**D（P0 未达标）→ 拒绝并修正**。最低交付线 C（见 `.hy/config.yaml`）。

## 七、违规处理

P0 → 立即中止 + 说明 + 修正建议；P1 → 警告并修正；P2（建议项）→ 提示后继续。

## 八、修订历史

| 日期 | 变更 |
|------|------|
| 2026-12-11 | 看板标出已纳入 Git 的项目：左侧图标、右侧项目名后的标记与仓库清单逐个标注，部分纳入时写明比例；判断只看仓库目录下是否有 `.git`。 |
| 2026-12-10 | 看板左侧项目目录可排序：默认按最后会话时间，可切换为按迭代数量；最后会话时间只读取自会话绑定与迭代元数据。 |
| 2026-11-18 | 增加全局项目看板 `/hy-dashboard`，生成或刷新单份本地 HTML。 |
| 2026-11-17 | Cursor 会话身份自动读取 `CURSOR_CONVERSATION_ID`，排在可移植 `HY_SESSION_ID` 之后、`CODEX_THREAD_ID` 之前。 |
| 2026-11-13 | 后端 Compose 配置增补缺项，先经用户批准再实施，固定容器命名并复用。 |
| 2026-10-16 | 原型改为可直接打开的本地 HTML，增加预览命令与文件页验证、存储退化规则。 |
| 2026-10-15 | 增加项目级产品原型目录及来源、模拟和阶段隔离规则。 |

---

*happlylong v0.1.2 · 单轨 lite · 零镜像 · 工具即真相*

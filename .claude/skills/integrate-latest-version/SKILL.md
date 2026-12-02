---
name: integrate-latest-version
description: Sync this fork with ZhuLinsen/daily_stock_analysis, resolve compatible conflicts semantically, and pause for user approval when a conflict changes a public contract or removes behavior.
---

# Integrate Latest Version

从原作者仓库同步最新代码，保留本仓库的有效定制，并对 breaking 冲突先给出集成选项、等待用户确认。

**Upstream**: https://github.com/ZhuLinsen/daily_stock_analysis

## Usage

```text
/integrate-latest-version [upstream_branch]
```

未指定分支时，通过远端 `HEAD` 解析默认分支。

## Instructions

全程遵循仓库根目录 `AGENTS.md`。目标是得到可审查、可验证的合并结果，不自动提交或推送。

### Step 1: 建立安全基线

记录当前分支、HEAD 和工作区状态：

```bash
git status --short --branch
git status --porcelain=v1
git symbolic-ref --quiet --short HEAD
git rev-parse HEAD
for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do
  test ! -e "$(git rev-parse --git-path "$state")" || echo "active: $state"
done
for state in rebase-merge rebase-apply; do
  test ! -d "$(git rev-parse --git-path "$state")" || echo "active: $state"
done
```

只有同时满足以下条件才继续：

- 工作区、暂存区和未跟踪文件均为空
- 当前不在 merge、rebase、cherry-pick 或 revert 中
- 当前分支不是 detached HEAD

条件不满足时停止，列出阻塞项。保护现场，不执行 `stash`、`reset`、`clean`、强制切分支或覆盖文件。

### Step 2: 获取原作者最新代码

```bash
UPSTREAM_URL=https://github.com/ZhuLinsen/daily_stock_analysis.git
git ls-remote --symref "$UPSTREAM_URL" HEAD
git rev-parse --is-shallow-repository
```

若仓库是 shallow clone，先从当前 `origin` 补全历史：

```bash
git fetch --unshallow origin
```

解析目标分支后，将其抓取到独立引用，不修改现有 remote 配置：

```bash
git fetch --no-tags "$UPSTREAM_URL" \
  "+refs/heads/<branch>:refs/remotes/original-upstream/<branch>"
```

记录本地 HEAD、上游 SHA 和共同祖先：

```bash
git rev-parse HEAD
git rev-parse "refs/remotes/original-upstream/<branch>"
git merge-base HEAD "refs/remotes/original-upstream/<branch>"
git merge-base --is-ancestor \
  "refs/remotes/original-upstream/<branch>" HEAD
```

找不到共同祖先时停止。把它视为仓库历史问题，不使用 `--allow-unrelated-histories`。

### Step 3: 先理解变更面

在修改工作树前检查提交和文件差异：

```bash
git log --oneline --decorate HEAD.."refs/remotes/original-upstream/<branch>"
git diff --stat HEAD..."refs/remotes/original-upstream/<branch>"
git diff --name-status HEAD..."refs/remotes/original-upstream/<branch>"
```

按 `AGENTS.md` 的边界标记高风险路径：配置、API/Schema、数据源 fallback、报告与通知、认证、调度、Web/Desktop、工作流、发布和依赖。

若 `merge-base --is-ancestor` 返回 0，表示本地已包含上游 SHA，输出“无需同步”并结束。

### Step 4: 创建可审查的合并结果

```bash
git merge --no-commit --no-ff "refs/remotes/original-upstream/<branch>"
```

无冲突时直接进入验证。有冲突时，逐文件读取 base、ours、theirs 和所有调用方：

```bash
git diff --name-only --diff-filter=U
git show :1:<path>
git show :2:<path>
git show :3:<path>
```

基于业务语义合并，不能整批选择 `ours` 或 `theirs`。结构化文件使用对应解析器校验，不用字符串拼接猜测结构。

可以自动解决的冲突：

- 注释、文案、导入、格式或文件移动，且运行语义明确不变
- 双方新增内容可无歧义组合
- 上游重构后，本地行为可通过现有接口等价迁移
- 测试或文档冲突能由最终实现唯一确定

自动解决后，检查同一语义涉及的 runtime、API/Web、CLI、配置、workflow、文档和测试，再 `git add <path>`。

### Step 5: Breaking 冲突必须暂停

出现以下任一情况时，保持 merge 状态并等待用户确认：

- API、Schema、CLI、配置键、默认值或环境变量语义不兼容
- 数据模型、持久化格式、报告载荷或通知格式不兼容
- 认证、权限、安全边界、调度或部署行为发生选择冲突
- fallback、超时、重试、错误处理或数据源优先级发生选择冲突
- 依赖 major 版本、运行时版本或构建/发布契约发生冲突
- 上游删除或替换本地仍在使用的能力
- 两侧实现都合理，但无法从代码、测试和文档证明唯一正确结果

向用户提供：

1. 冲突文件与相关调用链
2. base / ours / theirs 的行为差异
3. 至少两个可执行策略，优先包含兼容层方案
4. 每个策略的兼容性、迁移成本、测试范围和回滚方式
5. 推荐策略及源码依据

用户确认前，不解决这些文件，不创建临时 fallback 掩盖差异，也不声称同步完成。

### Step 6: 验证完整契约

确认没有未解决冲突：

```bash
git diff --check
git diff --name-only --diff-filter=U
git status --short
```

根据实际改动执行 `AGENTS.md` 验证矩阵：

- AI 治理资产：`python scripts/check_ai_assets.py`
- Python 后端：优先 `./scripts/ci_gate.sh`，最低执行变更文件的 `py_compile`
- Web：`cd apps/dsa-web && npm ci && npm run lint && npm run build`
- Desktop：先构建 Web，再构建 Desktop

检查上游新增或修改的配置、用户可见行为和文档是否已经在本地完整落地。验证失败时保留证据，不提交。

### Step 7: 交付同步报告

保存到 `.claude/reviews/integrations/upstream-YYYYMMDD-<sha>.md`，至少记录：

- 本地基线、上游分支和 SHA、共同祖先
- 上游变更摘要与本地定制影响面
- 冲突清单、自动解决依据、用户确认的 breaking 策略
- 已执行验证、失败或未验证项
- 兼容性、风险和回滚方式
- 当前状态：无需同步 / 等待 breaking 决策 / 合并待提交

合并与验证完成后，请用户审查结果。只有用户明确确认后才执行 `git commit`、`git push` 或创建 PR。

## Actions Requiring Confirmation

1. Breaking 冲突的集成策略
2. 创建或切换分支
3. `git commit`
4. `git push`
5. 创建或更新 PR

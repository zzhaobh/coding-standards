# Coding Standards

[![Check skills](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml/badge.svg)](https://github.com/zzhaobh/coding-standards/actions/workflows/review.yml)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)

**让每一次重构都能说明，哪项重复决策消失了，哪些调用方因此更简单，原来的行为如何得到保留。**

Two composable agent skills for Python engineering and TitanInfra development. A local CLI compares a Git commit or a pre-edit snapshot against the working tree. Review complexity, dependency cycles, hidden coupling and behavior with the same evidence. [English quick start](#english-quick-start) · [设计来源](SOURCES.md)

| 在做什么 | 使用哪个入口 | 最终拿到什么 |
|---|---|---|
| 写 Python、审 PR、定位技术债 | [`$engineering-review`](skills/engineering-review/SKILL.md) | 新增和恶化的诊断、复杂度变化、调用路径、共改线索、验证方法 |
| 开发或二次开发 TitanInfra | [`$titaninfra-architecture-review`](skills/titaninfra-architecture-review/SKILL.md) | 同一份报告，增加 Grain、模型、训练策略、发布和恢复的职责判断与验收 |

两个入口共用一个检查器。项目差异保存在[一份 TOML](skills/titaninfra-architecture-review/boundaries.toml) 中。可以只运行命令行，也可以让支持 `SKILL.md` 的 Agent 帮忙解释发现。

## 安装

需要 Git、Python 3.12+ 和 PATH 中的 Ruff。CI 使用 Ruff 0.16.7。如果已有兼容版本，可以直接使用。检查器只依赖 Python 标准库和这两个命令行工具。

```bash
git clone https://github.com/zzhaobh/coding-standards.git
cd coding-standards
export SKILLS="$PWD/skills"
export REVIEW="$SKILLS/engineering-review/scripts/review.py"
export POLICY="$SKILLS/titaninfra-architecture-review/boundaries.toml"
```

在 macOS 或 Linux 上，可以将两个目录链接到 Codex 的用户技能目录。已有同名目录时保留原内容。安装后保留克隆目录，更新前先审查变更。

```bash
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
for name in engineering-review titaninfra-architecture-review; do
  if [ ! -e "$dest/$name" ] && [ ! -L "$dest/$name" ]; then
    ln -s "$SKILLS/$name" "$dest/$name"
  fi
done
```

其他 Agent 可以直接使用 `skills/` 下的两个目录。仅做通用 Python 开发可单独安装 `engineering-review`。两个目录放在同一层时，TitanInfra 入口可以直接复用检查器。

## 开发时使用

在目标 Git 仓库中运行。下面的 `--policy` 是 TitanInfra 的可选策略，普通 Python 项目可以省略或替换成自己的规则。

```bash
# 日常开发，包含已暂存、未暂存、删除和新建的 Python 文件
python3.12 -B "$REVIEW" --base HEAD

# 跨模块审查，比较目标分支的合并基点和当前工作树
base="$(git merge-base HEAD origin/main)"
python3.12 -B "$REVIEW" --base "$base" --policy "$POLICY" --full --history 300

# 已有其他未提交改动时，开工前记录本地基线
before="$(mktemp)"
python3.12 -B "$REVIEW" --policy "$POLICY" --snapshot > "$before"
# 完成一轮编辑后，审查时间窗口内的变化
python3.12 -B "$REVIEW" --policy "$POLICY" --since "$before" --json
```

快照含路径、摘要和诊断，请在本机使用并在完成后清理。快照无法区分同一窗口内不同作者的修改。检查器不导入目标项目、不改写目标文件、不创建 Git 钩子，也不上传源码。

### 一次实际审查应该怎样推进

假设一个算子模块为支持新模型而读取 `GRPOConfig`，同时圈复杂度从 12 升到 16。

1. 检查器定位新依赖和恶化的函数。Agent 从 recipe 追到运行时调用者，判断算子需要的是张量布局、调度策略，还是两者都有。
2. 用相同布局更换调度，再固定调度更换布局。保留真正导致失败的约束，把跨域组合交还给已有计划层。确认其他模型无需同步修改。
3. 复跑相同输入与独立负例。检查迁出代码、依赖、每模块覆盖率和热路径成本。把未验证部分与实际结果分开报告。

这是一个示例。仓库不包含业务源码、训练数据或生产扫描结果。

### 结果解释

| 退出码 | 含义 |
|---|---|
| `0` | 未发现新增或恶化的规则诊断，或已成功生成快照 |
| `1` | 出现新增或恶化诊断，需要核实 |
| `2` | 基线、源文件、外部命令或参数有问题，未完成检查 |

C901 初始阈值为 10，可用 `--max-complexity` 指定。旧函数复杂度从 15 降到 12 会记录为改善。依赖规模、循环示例和历史共改用于解释风险，不直接决定退出码。静态报告不证明测试覆盖率、训练效率或兼容性。

详细口径见[证据与工具](skills/engineering-review/references/evidence.md)和[TitanInfra 验收矩阵](skills/titaninfra-architecture-review/references/acceptance.md)。

## English quick start

From a Python 3.12+ environment with Git and Ruff on PATH, run the following inside the repository being reviewed. Set `SKILLS` to the absolute path of this library's `skills` directory.

```bash
python3.12 -B "$SKILLS/engineering-review/scripts/review.py" --base HEAD --full --json
```

For TitanInfra, append `--policy "$SKILLS/titaninfra-architecture-review/boundaries.toml"`. Use `--snapshot` before editing a dirty checkout and `--since FILE` afterwards. Use the same policy and toolchain for both. Exit 1 signals a new or worsened finding. Exit 2 means the review was incomplete. Review graph growth, test coverage and performance separately.

## 维护和贡献

在本仓库运行以下命令。测试使用临时 Git 仓库和合成输入，不需要 GPU 或 TitanInfra 私有依赖。

```bash
ruff format --check .
ruff check .
python3.12 -B -m unittest discover -s tests -v
```

新增检查请给出一个真实失败模式、一个最小坏样本和一个容易误报的合法样本。优先扩展既有证据和决策步骤。提交前检查差异，避免带入凭证、个人路径、内部链接或真实基线。

自研代码与 Skill 文档采用 [BSD-3-Clause](LICENSE)。设计来源、版本和上游许可见 [SOURCES.md](SOURCES.md) 与 [NOTICE](NOTICE)。

PYTHON ?= python3
REPORT := docs/design/rsi_technical_design
RUN_ACTIONS := run demo status resume review strategy web overview

# 保留用户原话中的美元符号、引号和换行，避免被 make 或 shell 当成表达式。
override TASK := $(value TASK)
override COMMENT := $(value COMMENT)
override ADVICE := $(value ADVICE)
override COVERAGE := $(value COVERAGE)
export ADVICE COVERAGE
export TASK COMMENT PROJECT DATA PROMPT TOOLS HOLDOUT CONFIG DAY SOURCE WAIT_SECONDS RUN ACTION ROUTE STUDIES POLICY WEB_PORT RSI_BOARD

.DEFAULT_GOAL := help
.PHONY: help experiment bundle-skill pack-skill install-skill install-claude board stop-board report check export $(RUN_ACTIONS)

help:
	@printf '%s\n' 'make install-skill  将 RSI Skill 链接到当前用户的 Codex 技能目录' \
	    'make install-claude 将 RSI Skill 链接到当前用户的 Claude Code 技能目录' \
	    'make bundle-skill  导出可用 git clone 安装的离线 Skill 包' \
	    'make pack-skill    离线生成 npm 安装包，输出到 local_data/exports/npm/' \
	    'make experiment PROJECT=项目根目录 CONFIG=实验计划.json，接续或查看用 RUN=任务ID' \
	    'make board     RUN=任务ID，重新打开 Skill 运行图' \
	    'make stop-board RUN=任务ID，关闭 Skill 运行图' \
	    'make web       启动本机运行工作台，默认 http://127.0.0.1:8765/，可指定 WEB_PORT' \
	    'make overview  导出当前引擎的节点级全局架构图，无需运行任务' \
	    'make demo      用合成订单完成一次离线研究，停在人工审批' \
	    'make run       TASK="对线上查询Agent今天的回复低分case进行优化"' \
	    '               可选 PROJECT DATA PROMPT TOOLS CONFIG HOLDOUT DAY SOURCE WAIT_SECONDS POLICY RSI_BOARD' \
	    'make status    RUN=运行标识，查看当前结果和报告路径' \
	    'make resume    RUN=运行标识，按原日期恢复，可补充缺失材料' \
	    'make review    RUN=运行标识 ACTION=approve|return|pause COMMENT="人工原话"' \
	    '               退回指定 ROUTE=cause|change|coverage。ADVICE 为可共享建议，补测必填 COVERAGE=场景标签' \
	    'make strategy  RUN=原课题 STUDIES="新课题1 新课题2"，验证同预算选案顺序' \
	    'make report    查看架构审阅稿及原定稿路径' \
	    'make check     检查引擎和 Skill 入口，校验设计文档' \
	    'make export    从原定稿导出交互图和 SVG 到 local_data/exports/'

bundle-skill:
	@$(PYTHON) -I -B scripts/bundle_skill.py

pack-skill:
	@mkdir -p local_data/exports/npm
	@cd skills/rsi && npm pack --offline --ignore-scripts --pack-destination ../../local_data/exports/npm

install-skill install-claude:
	@set -eu; \
	src="$$(pwd -P)/skills/rsi"; \
	test -f "$$src/SKILL.md"; \
	if [ "$@" = install-claude ]; then \
	    dir="$${CLAUDE_CONFIG_DIR:-$$HOME/.claude}/skills"; \
	else \
	    dir="$${CODEX_HOME:-$$HOME/.codex}/skills"; \
	    user_skill="$$HOME/.agents/skills/rsi"; \
	    if [ "$$user_skill" -ef . ] || [ "$$dir/rsi" -ef . ]; then \
	        printf '仓库已在 Codex 技能目录，无需重复安装 %s\n' "$$src"; exit 0; \
	    fi; \
	    if [ "$$dir/rsi" != "$$user_skill" ] && { [ -e "$$user_skill" ] || [ -L "$$user_skill" ]; }; then \
	        printf '已有用户级 RSI，未重复安装 %s\n' "$$user_skill" >&2; exit 1; \
	    fi; \
	fi; \
	mkdir -p -- "$$dir"; \
	if [ ! "$$dir/rsi" -ef "$$src" ]; then \
	    if [ -e "$$dir/rsi" ] || [ -L "$$dir/rsi" ]; then \
	        printf '已有其他技能，未覆盖 %s\n' "$$dir/rsi" >&2; exit 1; \
	    fi; \
	    ln -sT -- "$$src" "$$dir/rsi"; \
	fi; \
	printf '已链接 %s\n' "$$dir/rsi"

experiment:
	@exec $(PYTHON) -I -B skills/rsi/scripts/experiment.py --project "$${PROJECT:-.}" --run "$$RUN" --input "$$CONFIG"

board stop-board:
	@$(PYTHON) -I -B skills/rsi/scripts/board.py $(if $(filter board,$@),show,stop) "$$RUN"

$(RUN_ACTIONS):
	@PYTHONPATH=src $(PYTHON) -B -m rsi $@

report:
	@printf '%s\n' "$(CURDIR)/docs/drafts/engine/rsi_technical_design.html" "$(CURDIR)/$(REPORT).html" "$(CURDIR)/$(REPORT).md"

check:
	PYTHONPATH=src $(PYTHON) -B -c "import rsi.__main__"
	@$(PYTHON) -I -B skills/rsi/scripts/board.py --help >/dev/null
	@$(PYTHON) -I -B skills/rsi/scripts/experiment.py --help >/dev/null
	@cd docs/design && sha256sum -c SHA256SUMS

export:
	$(PYTHON) -B scripts/export_architecture.py

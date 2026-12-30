PYTHON ?= python3
SKILL_DIR ?= .
RUN_ACTIONS := run demo status resume review strategy web overview

# 保留用户原话中的美元符号、引号和换行，避免被 make 或 shell 当成表达式。
override TASK := $(value TASK)
override COMMENT := $(value COMMENT)
override ADVICE := $(value ADVICE)
override COVERAGE := $(value COVERAGE)
export ADVICE COVERAGE
export TASK COMMENT PROJECT DATA PROMPT TOOLS HOLDOUT CONFIG DAY SOURCE WAIT_SECONDS RUN ACTION ROUTE STUDIES POLICY WEB_PORT RSI_BOARD

.DEFAULT_GOAL := help
.PHONY: help runtime-help experiment board stop-board next brief $(RUN_ACTIONS)
help: runtime-help

runtime-help:
	@printf '%s\n' 'make experiment PROJECT=项目根目录 CONFIG=实验计划.json，接续或查看用 RUN=任务ID' \
	    'make next      RUN=任务ID，查看计划、当前缺项和接续上下文' \
	    'make brief     RUN=任务ID，按本人会话领取当前节点材料' \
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
	    'make strategy  RUN=原课题 STUDIES="新课题1 新课题2"，验证同预算选案顺序'

experiment:
	@exec $(PYTHON) -I -B $(SKILL_DIR)/scripts/experiment.py --project "$${PROJECT:-.}" --run "$$RUN" --input "$$CONFIG"

next brief:
	@$(PYTHON) -I -B $(SKILL_DIR)/scripts/board.py $@ "$$RUN"

board stop-board:
	@$(PYTHON) -I -B $(SKILL_DIR)/scripts/board.py $(if $(filter board,$@),show,stop) "$$RUN"

$(RUN_ACTIONS):
	@PYTHONPATH=src $(PYTHON) -B -m rsi $@

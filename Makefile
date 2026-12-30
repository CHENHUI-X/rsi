SKILL_DIR := skills/rsi
include skills/rsi/Makefile

REPORT := docs/design/rsi_technical_design
.PHONY: bundle-skill pack-skill install-skill install-claude report check export

help:
	@printf '%s\n' 'make install-skill  将 RSI Skill 链接到当前用户的 Codex 技能目录' \
	    'make install-claude 将 RSI Skill 链接到当前用户的 Claude Code 技能目录' \
	    'make bundle-skill  导出可用 git clone 安装的离线 Skill 包' \
	    'make pack-skill    离线生成 npm 安装包，输出到 local_data/exports/npm/' \
	    'make report    查看架构审阅稿及原定稿路径' \
	    'make check     检查引擎、Skill 入口和安装命令，校验设计文档' \
	    'make export    从原定稿导出交互图和 SVG 到 local_data/exports/'

bundle-skill:
	@$(PYTHON) -I -B scripts/bundle_skill.py

pack-skill:
	@$(PYTHON) -I -B scripts/bundle_skill.py --npm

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
	    ln -s -- "$$src" "$$dir/rsi"; \
	fi; \
	printf '已链接 %s\n' "$$dir/rsi"

report:
	@printf '%s\n' "$(CURDIR)/docs/drafts/engine/rsi_technical_design.html" "$(CURDIR)/$(REPORT).html" "$(CURDIR)/$(REPORT).md"

check:
	PYTHONPATH=src $(PYTHON) -B -c "import rsi.__main__"
	@$(PYTHON) -I -B skills/rsi/scripts/board.py --help >/dev/null
	@$(PYTHON) -I -B skills/rsi/scripts/experiment.py --help >/dev/null
	@cd docs/design && if command -v sha256sum >/dev/null 2>&1; then sha256sum -c SHA256SUMS; else shasum -a 256 -c SHA256SUMS; fi
	@$(PYTHON) -B tests/test_install.py

export:
	$(PYTHON) -B scripts/export_architecture.py

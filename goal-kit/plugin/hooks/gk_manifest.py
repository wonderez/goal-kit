# -*- coding: utf-8 -*-
"""安装清单：唯一来源。install.py 与 gk_cli.py 都从这里取，避免两处漂移。"""

PAYLOAD = [
    ("commands/goal.md", "commands/goal.md"),
    ("skills/goal/SKILL.md", "skills/goal/SKILL.md"),
    ("hooks/goal_gate.py", "hooks/goal_gate.py"),
    ("hooks/gk_core.py", "hooks/gk_core.py"),
    ("hooks/gk_ops.py", "hooks/gk_ops.py"),
    ("hooks/gk_report.py", "hooks/gk_report.py"),
    ("hooks/gk_ledger.py", "hooks/gk_ledger.py"),
    ("hooks/gk_state.py", "hooks/gk_state.py"),
    ("hooks/gk_cli.py", "hooks/gk_cli.py"),
    ("hooks/gk_manifest.py", "hooks/gk_manifest.py"),
    ("hooks/gk_archive.py", "hooks/gk_archive.py"),
    ("hooks/gk_panel.py", "hooks/gk_panel.py"),
    ("hooks/gk_inject.py", "hooks/gk_inject.py"),
    ("hooks/gk_cdp.py", "hooks/gk_cdp.py"),
    ("hooks/gk_view.py", "hooks/gk_view.py"),
    ("hooks/gk_supervisor.py", "hooks/gk_supervisor.py"),
    ("hooks/gk_sessions.py", "hooks/gk_sessions.py"),
    ("bin/goalkit", "bin/goalkit"),
    ("bin/goalkit.cmd", "bin/goalkit.cmd"),
]

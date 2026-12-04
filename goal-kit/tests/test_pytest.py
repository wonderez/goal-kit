# -*- coding: utf-8 -*-
"""pytest 入口：把 selftest 的 63 个场景拆成独立用例，失败时能看到是哪一条断言。

selftest.py 保留原样——它不依赖 pytest，双击/CI 都能跑；
这里只做适配：每个 case 前后比对 FAILED，新增的失败即该用例失败。
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import selftest  # noqa: E402

CASES = [
    "case_rounds", "case_no_progress", "case_progress_resets", "case_done", "case_cheat",
    "case_no_section", "case_no_file", "case_paused", "case_sessions", "case_auto_evidence",
    "case_retry", "case_other_fp", "case_stop_switch", "case_deadline", "case_strict",
    "case_multi_goal", "case_upward", "case_system_message", "case_gap_and_boundary",
    "case_vague_check", "case_blocked", "case_crlf", "case_read_write", "case_doctor",
    "case_error_alias", "case_session_fallback", "case_gate", "case_no_drift", "case_path_norm",
    "case_live", "case_dup_scope", "case_project_root", "case_deference", "case_foreign",
    "case_stale", "case_max_total", "case_gate_cmd", "case_gate_required", "case_heartbeat", "case_status",
    "case_cli", "case_path_install", "case_path_uninstall", "case_no_gate_cmds",
    "case_uninstall", "case_purge", "case_melt_once", "case_uninstall_missing",
    "case_check_state", "case_gate_fp", "case_doctor_gate", "case_function_call_format",
    "case_sync", "case_quant_hint", "case_unbacked_names", "case_doctor_unfinished",
    "case_auto_log_rounds", "case_queue", "case_fp_auto_log", "case_unlimited_sysmsg",
    "case_item_verify", "case_check_verify_display", "case_strict_decomp", "case_rounds_log",
    "case_auto_keep", "case_check", "case_baseline", "case_cursor_shared", "case_multi_section",
    "case_archive_subsection", "case_evidence_empty_partial", "case_close_verify",
    "case_allow_log", "case_doctor_state_files", "case_archive_merge", "case_sysmsg_title", "case_task_hint", "case_panel_once",
    "case_sessions_cache", "case_pointer_guard", "case_pointer_sessions", "case_pointer_stale",
    "case_event_decode", "case_trust_gate",
    "case_round_total", "case_rounds_why", "case_doctor_warn", "case_ops_budget",
    "case_supervisor_exit",
]


@pytest.mark.parametrize("name", CASES, ids=lambda n: n.replace("case_", ""))
def test_case(name):
    before = list(selftest.FAILED)
    try:
        getattr(selftest, name)()
    finally:
        failed = [x for x in selftest.FAILED if x not in before]
    assert not failed, "、".join(failed)

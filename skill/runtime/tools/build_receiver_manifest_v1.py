"""Mechanical release/local-reviewed overlay manifest; never called on run.

Preserve the existing explicit source allowlist. Do not scan private runtime
configs, accounts, screenshots, logs, environments, or other project folders.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDITIONS = ('startup_transition_v1.py','battle_incident_v1.py','tools/battle_review_v1.py','stronghold_badges_trial_v1.py','operator_module_queue_v1.py','scan_retry_v1.py','poll_frames_v1.py','paradox_simulation_v1.py','tests/test_receiver_paradox_v1.py','ark.py', 'arknights_auto.py', 'receiver_setup_v1.py', 'receiver_catalog_v1.py',
    'receiver_operations_v1.py', 'receiver_session_v1.py', 'receiver_goals_v1.py',
    'maa_mainline_index_v1.py', 'tests/test_maa_mainline_index_v1.py', 'tests/test_startup_sync_v1.py',
    'tests/test_mainline_environments_v1.py',
    'tests/test_event_route_hot_resource_v1.py','ark_modules/stage_proof.py',
    'receiver_store_followup_v1.py','tests/test_receiver_remaining_v1.py','maa_queue_submit_v2.py',
    'receiver_context_v1.py','tests/test_single_chat_v1.py','receiver_habits_v2.py','tests/test_receiver_habits_v2.py','upgrade_bases_v2.json',
    'daily_execution_vector_v1.py','module_mission_supply_v1.py','module_mission_energy_v1.py','tests/test_receiver_execution_evidence_v127.py',
    'receiver_sss_formation_v1.py', 'config/receiver_profile.example.json',
    'tests/test_receiver_entry_v1.py', 'tests/probe_receiver_assembly_v1.py',
    'tests/test_direct_v6_ocr_v1.py','tests/test_receiver_maa_release_gates.py',
    'daily_event_toolbox_v1.py','event_toolbox_gui_v1.py','event_shop_settlement_v1.py','tools/maa_gui_control_v1.py',
    'tools/review_event_toolbox_effect_v1.py','tools/reconcile_event_gui_receipt_v1.py','config/event_toolbox_profiles.json',
    'tools/build_receiver_manifest_v1.py','mumu_install_v1.py','terminal_affairs_v1.py',
    'tools/install_bili_client_update_v1.py','tools/download_bili_apk_v1.py','tests/test_receiver_first_boot_v1.py',
    'ark_window_style.py','ark_window_style.ps1','visible_window_v1.py',
    'tests/test_receiver_supervision_v1.py','tools/chat_screenshot_preview.py',
    'receiver_onboard_v1.py','tests/test_receiver_onboard_v1.py','receiver_upgrade_v1.py','tests/test_receiver_upgrade_v1.py',
    'base_todo_signal_v1.py','operation_collection_v1.py','operator_batch_recovery_v1.py','tests/test_batch_signal_v1.py')


def build(root=ROOT):
    root = Path(root).resolve()
    path = root / 'SOURCE_MANIFEST.json'
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    names = {r['path'] for r in data['files']} | set(ADDITIONS) | {'player_module_v1.py','receiver_resume_v1.py',
        'funded_activity_v1.py','event_map_reuse_v1.py','os_reopen_route_v1.py','receiver_farm_scope_v1.py',
        'tests/test_receiver_verified_handoff_v1.py','receiver_box_v1.py','module_inventory_v1.py',
        'module_target_flow_v1.py','module_mission_recipe_v1.py','operator_threshold_v1.py','paradox_batch_v1.py',
        'operator_account_progress_v1.py','workshop_materials_v1.py','dualchip_mfg_v1.py','promotion_material_supply_v1.py',
        'operator_roster_cursor_v1.py','tests/test_operator_roster_cursor_v1.py',
        'operator_roster_page_v1.py','executor_result_notice_v1.py','executor_turn_end_v1.py','starlight_store_route_v1.py','event_store_review_v1.py','feature_frame_brief_v1.py',
        'tests/test_operator_account_progress_v1.py','tests/test_workshop_materials_v1.py','tests/test_dualchip_mfg_v1.py','tests/test_promotion_material_supply_v1.py',
        'tests/test_receiver_box_inventory_v1.py','tests/test_module_target_flow_v1.py',
        'tests/test_module_mission_recipe_v1.py','tests/test_operator_threshold_public_v1.py','tests/test_paradox_batch_v1.py',
        'operator_named_locator_retry_v1.py','tests/test_operator_named_locator_retry_v1.py'}
    # The project adapter belongs only to the managed local installation.
    names.update({'maa_disconnect_v1.py','maa_offline_shift_v1.py','tests/test_maa_disconnect_v1.py',
                  'tests/test_maa_offline_shift.py','tests/test_maa_update_dialog_bound.py'})
    names.update({'owned_app_exit_v1.py','starlight_store_close_v1.py','daily_base_trade_first_v1.py',
                  'roguelike_growth_nodes_v2.py','blackflow_visual_v1.py','tests/test_latest_store_exit.py'})
    names.discard('receiver_project_route_v1.py')
    names.update({'base_trust_rotation_v1.py','tests/test_receiver_trust_rotation.py'})
    names.update({'event_sections_v1.py','event_ui_history.json','tests/test_event_sections_v1.py'})
    names.add('tests/test_activity_direct_v1.py')
    names.add('tests/test_reward_return_v1.py')
    names.add('tests/test_free_special_daily_v1.py')
    names.update({'rerun_goals_v1.py','tests/test_rerun_goals_v1.py','activity_phase_v1.py','tests/test_phase_goals_v1.py'})
    names.update({'fight_outcome_v1.py','tests/test_fight_outcome_v1.py'})
    names.add('tests/test_stacked_store_header_v1.py')
    names.add('tests/test_event_live_route_hints.py')
    names.update({'tests/test_selected_closeout.py','tests/test_zero_quantity_exit.py','tests/test_update_overlay.py'})
    names.update({'activity_sanity_format_v1.py','event_store_compat_v1.py','tests/test_activity_compat_v1.py'})
    names.update({'task_tab_awards_v1.py','tests/test_task_tab_awards_v1.py'})
    names.update({'mechanist_training_v1.py','tests/test_mechanist_training_v1.py'})
    names.update({'reward_transition_v1.py','tests/test_outfit_preview_v1.py'})
    names.update({'copilot_event_pair_v1.py','copilot_mode_policy_v1.py'})
    names.update({'maa_window_handle_v3.py','tests/test_maa_minimized_login_20261221.py'})
    names.update({'event_infinite_store_v1.py','tests/test_infinite_store_v1.py'})
    names.add('tests/test_scan_only_store.py')
    names.update({'daily_farm_closeout_v1.py','receiver_gui_location_v1.py'})
    names.update({'task_axis_v1.py','tests/test_receiver_axis.py'})
    names.update({'navigation_routes_v1.py','navigation_tree_v1.json','maa_navigation_resources_v1.py',
                  'tests/test_navigation_routes_v1.py'})
    names.add('tests/test_daily_home_state_v1.py')
    names.add('tests/test_ocr_ready_before_login.py')
    names.update({'frame_pipeline_v1.py','tests/test_frame_pipeline_v1.py'})
    names.update({'ark_modules/room_facts.py','tests/test_room_facts_v1.py'})
    names.add('tests/test_axis_material_selection.py')
    names.add('tests/test_terminal_store_return.py')
    names.add('tests/test_store_window_v1.py')
    names.add('tests/test_cold_gate_recovery.py')
    names.update({'maa_update_brief_v1.py','tests/test_maa_update_brief_v1.py','tests/test_late_cleanup_binding.py'})
    names.update({'maa_release_delta_v1.py','maa_stable_features_v1.py','tests/test_maa_stable_delta_v1.py'})
    names.discard('event_attention_dispatch.py')
    rows = []
    for name in sorted(names):
        source = (root / name).resolve()
        source.relative_to(root)
        raw = source.read_bytes()
        rows.append(dict(path=name, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()))
    release=json.loads((root.parent/'release.json').read_text('utf-8-sig'))
    data.update(files=rows, kind='source-integrity-only', version=release['version'])
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return dict(status='source_manifest_rebuilt_after_review', files=len(rows),
                game_actions=0, live_verified=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--after-local-review', action='store_true', required=True,
                        help='显式合并/检查代码后重建源码清单；运行流程绝不会自动调用')
    parser.parse_args()
    print(json.dumps(build(), ensure_ascii=False))

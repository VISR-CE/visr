/* The engine as the visr-v0.6.25 release has it (cloud_saves.c and its header beside this file, unchanged but for the name of the header), under
   names of its own, so that a test can run it on one simulated device and the current engine on another. Released
   builds keep syncing with the same iCloud data for as long as anyone has them installed. Force-included (-include)
   ahead of that cloud_saves.c, and included by the tests that call it. Do not edit or fix the two copies. */
#ifndef RELEASED_CLOUD_SAVES_NAMES_H
#define RELEASED_CLOUD_SAVES_NAMES_H

#define cloud_checkpoint_check released_cloud_checkpoint_check
#define cloud_engine_answer released_cloud_engine_answer
#define cloud_engine_create released_cloud_engine_create
#define cloud_engine_delete_cloud released_cloud_engine_delete_cloud
#define cloud_engine_destroy released_cloud_engine_destroy
#define cloud_engine_local_delete released_cloud_engine_local_delete
#define cloud_engine_notice released_cloud_engine_notice
#define cloud_engine_notice_done released_cloud_engine_notice_done
#define cloud_engine_restore_copy released_cloud_engine_restore_copy
#define cloud_engine_state released_cloud_engine_state
#define cloud_engine_sync released_cloud_engine_sync
#define cloud_engine_synced_slots released_cloud_engine_synced_slots
#define cloud_file_name_valid released_cloud_file_name_valid
#define cloud_level_title released_cloud_level_title
#define cloud_local_signature released_cloud_local_signature
#define cloud_local_signatures released_cloud_local_signatures
#define cloud_local_slot_count released_cloud_local_slot_count
#define cloud_meta_get released_cloud_meta_get
#define cloud_note_local_delete released_cloud_note_local_delete
#define cloud_pacing_due released_cloud_pacing_due
#define cloud_pacing_passed released_cloud_pacing_passed
#define cloud_saves_set_save_io released_cloud_saves_set_save_io
#define cloud_sha256_hex released_cloud_sha256_hex
#define cloud_slot_id_valid released_cloud_slot_id_valid
#define cloud_slot_of_path released_cloud_slot_of_path
#define cloud_summary_compare released_cloud_summary_compare

#endif

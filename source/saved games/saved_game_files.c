/*
SAVED_GAME_FILES.C

symbols in this file:
001B2330 0050:
	_saved_game_files_dispose (0000)
001B2380 0110:
	_saved_game_file_close (0000)
001B2490 0010:
	_saved_game_file_get_type (0000)
001B24A0 0010:
	_saved_game_files_notify_memory_units_changed (0000)
001B24B0 0130:
	_saved_game_file_get_useable_untitled_profile_name (0000)
001B25E0 0020:
	_saved_game_files_take_mutex (0000)
001B2600 0010:
	_saved_game_files_release_mutex (0000)
001B2610 00d0:
	_saved_game_perform_file_system_checks (0000)
001B26E0 0060:
	_saved_game_file_name_unique (0000)
001B2740 00d0:
	_saved_game_file_remember_player1_last_used_profile_directory (0000)
001B2810 00e0:
	_saved_game_file_retrieve_player1_last_used_profile_directory (0000)
001B28F0 00d0:
	_saved_game_file_remember_last_used_multiplayer_variant_directory (0000)
001B29C0 00e0:
	_saved_game_file_retrieve_last_used_multiplayer_variant_directory (0000)
001B2AA0 00d0:
	_saved_game_file_remember_last_used_multiplayer_map (0000)
001B2B70 00e0:
	_saved_game_file_retrieve_last_used_multiplayer_map (0000)
001B2C50 0090:
	_saved_game_file_generate_checksum (0000)
001B2CE0 0060:
	_find_and_create_directory_if_necessary (0000)
001B2D40 00d0:
	_enumerate_saved_game_files_start (0000)
001B2E10 0090:
	_enumerate_saved_game_files_end (0000)
001B2EA0 0080:
	_enumerate_saved_game_file (0000)
001B2F20 00d0:
	_enumerate_mapfile_start (0000)
001B2FF0 00a0:
	_enumerate_mapfile_end (0000)
001B3090 0070:
	_enumerate_saved_game_file_from_mapfile (0000)
001B3100 00d0:
	_code_001b3100 (0000)
001B31D0 0020:
	_code_001b31d0 (0000)
001B31F0 0010:
	_code_001b31f0 (0000)
001B3200 0040:
	_code_001b3200 (0000)
001B3240 0180:
	_saved_game_files_initialize (0000)
001B33C0 0160:
	_saved_game_file_find_profile_index_for_directory_path (0000)
001B3520 0210:
	_enumerate_default_playlist_profiles (0000)
001B3730 0200:
	_enumerate_default_player_profiles (0000)
001B3930 01f0:
	_code_001b3930 (0000)
001B3B20 01e0:
	_code_001b3b20 (0000)
001B3D00 01e0:
	_append_entry_to_mapfile (0000)
001B3EE0 0210:
	_code_001b3ee0 (0000)
001B40F0 00c0:
	_saved_game_file_get_display_name (0000)
001B41B0 0190:
	_delete_enumerated_saved_game_file (0000)
001B4340 0140:
	_saved_game_file_open (0000)
001B4480 0410:
	_synchronize_metadata_display_name_with_profile_name (0000)
001B4890 0170:
	_saved_game_file_get_path_to_enclosing_directory (0000)
001B4A00 0020:
	_enumerate_default_profiles (0000)
001B4A20 00e0:
	_saved_game_files_delete_all_custom_profiles (0000)
001B4B00 03e0:
	_code_001b4b00 (0000)
001B4EE0 0170:
	_saved_game_files_enumerate_available_to_local_player_index (0000)
001B5050 0390:
	_create_enumerated_saved_game_file (0000)
001B53E0 0010:
	_enumerate_memory_units_test (0000)
002A8D84 0012:
	??_C@_0BC@BLJJLBEA@z?3?2saved?2hdmu?4map?$AA@ (0000)
002A8D98 0008:
	??_C@_17FKFHCLLD@?$AAu?$AA?3?$AA?2?$AA?$AA@ (0000)
002A8DA0 004f:
	??_C@_0EP@JOKBKMKA@?$CIn?5?$DO?$DN?50?$CJ?5?$CG?$CG?5?$CIn?5?$DM?5MAXIMUM_ENUMERA@ (0000)
002A8DF0 003d:
	??_C@_0DN@CMOABJFE@?$CImemory_unit?5?$DO?$DN?50?$CJ?5?$CG?$CG?5?$CImemory_un@ (0000)
002A8E30 0038:
	??_C@_0DI@BLCHBGML@?$CItype?5?$DO?$DN?50?$CJ?5?$CG?$CG?5?$CItype?5?$DM?5NUMBER_OF@ (0000)
002A8E68 0010:
	??_C@_0BA@MBMMLDEH@saved_game_file?$AA@ (0000)
002A8E78 0025:
	??_C@_0CF@CEEMDCJB@memory_unit?$DN?$DN_memory_unit_hard_d@ (0000)
002A8EA0 002e:
	??_C@_0CO@BCKNNIIL@c?3?2halo?2SOURCE?2saved?5games?2saved@ (0000)
002A8ED0 0027:
	??_C@_0CH@CABJEKBN@unicode?5string?5lis?5tag?5?8?$CFs?8?5not?5@ (0000)
002A8EF8 0034:
	??_C@_0DE@CCNCBHIA@?$CFd?5untitled?5saved?5games?$CB?5clean?5u@ (0000)
002A8F2C 000d:
	??_C@_0N@MFJAINNC@display_name?$AA@ (0000)
002A8F3C 0014:
	??_C@_0BE@IECHMDLN@XFindClose?$CI?$CJ?5failed?$AA@ (0000)
002A8F50 0014:
	??_C@_0BE@CGBFGEE@failed?5to?5open?5?8?$CFs?8?$AA@ (0000)
002A8F64 0018:
	??_C@_0BI@MCDBLMHO@failed?5to?5write?5to?5?8?$CFs?8?$AA@ (0000)
002A8F7C 0010:
	??_C@_0BA@BHIDMPPN@z?3?2lastprof?4txt?$AA@ (0000)
002A8F8C 000f:
	??_C@_0P@PDDLANDF@directory_path?$AA@ (0000)
002A8F9C 0019:
	??_C@_0BJ@ILDCNDOH@failed?5to?5read?5from?5?8?$CFs?8?$AA@ (0000)
002A8FB8 0010:
	??_C@_0BA@GCCIPEDG@z?3?2lastmpvr?4txt?$AA@ (0000)
002A8FC8 0010:
	??_C@_0BA@EKDJJNAJ@z?3?2lastmpmp?4txt?$AA@ (0000)
002A8FD8 0022:
	??_C@_0CC@DICJHHNG@XCalculateSignatureBegin?$CI?$CJ?5faile@ (0000)
002A8FFC 0020:
	??_C@_0CA@BGPLEIOJ@XCalculateSignatureEnd?$CI?$CJ?5failed?$AA@ (0000)
002A901C 0023:
	??_C@_0CD@OOPOLAPI@XCalculateSignatureUpdate?$CI?$CJ?5fail@ (0000)
002A9040 003e:
	??_C@_0DO@OBENHPBA@failed?5to?5create?1open?5memory?5uni@ (0000)
002A9080 0032:
	??_C@_0DC@DCDLAELL@?$CBsaved_game_files_globals?4enumer@ (0000)
002A90B4 0038:
	??_C@_0DI@CJIBOJAO@failed?5to?5close?5memory?5unit?5mapf@ (0000)
002A90EC 0031:
	??_C@_0DB@KHEBAFBL@saved_game_files_globals?4enumera@ (0000)
002A9120 0075:
	??_C@_0HF@NCILHCBD@the?5maximum?5number?5of?5game?5files@ (0000)
002A9198 0074:
	??_C@_0HE@GEFEBPLI@?$CIsaved_game_files_globals?4enumer@ (0000)
002A920C 0037:
	??_C@_0DH@DJMMBFFB@failed?5to?5open?5memory?5unit?5mapfi@ (0000)
002A9244 003c:
	??_C@_0DM@EFLKMKHM@memory?5unit?5mapfile?5for?5memory?5u@ (0000)
002A9280 002b:
	??_C@_0CL@MMBPEKOF@memory_unit_index?$DN?$DN_memory_unit_@ (0000)
002A92AC 0030:
	??_C@_0DA@KEOPEIAD@enumerate_mapfile_end?5FAILED?5on?5@ (0000)
002A92DC 002b:
	??_C@_0CL@FKDAGGDC@memory_unit_index?5?$DM?5NUMBER_OF_ME@ (0000)
002A9308 0026:
	??_C@_0CG@FDNENFMO@failed?5to?5initialize?5saved?5game?5@ (0000)
002A9330 0023:
	??_C@_0CD@KMFKMCGK@z?3?2saved?2recordings?2last_recordi@ (0000)
002A9354 0014:
	??_C@_0BE@MAHLJIHA@z?3?2saved?2recordings?$AA@ (0000)
002A9368 0024:
	??_C@_0CE@CPPICPII@z?3?2saved?2playlists?2default_playl@ (0000)
002A938C 0013:
	??_C@_0BD@CHHCNEEE@z?3?2saved?2playlists?$AA@ (0000)
002A93A0 0029:
	??_C@_0CJ@KMIGNJIF@z?3?2saved?2player_profiles?2default@ (0000)
002A93CC 0019:
	??_C@_0BJ@MMFOMMHB@z?3?2saved?2player_profiles?$AA@ (0000)
002A93E8 0025:
	??_C@_0CF@DJNNNPAO@failed?5to?5find?1create?5?8?$CFs?8?5direc@ (0000)
002A9410 0009:
	??_C@_08KEDOBHNG@z?3?2saved?$AA@ (0000)
002A941C 0025:
	??_C@_0CF@EDJJLFDE@failed?5to?5take?5save?5game?5files?5m@ (0000)
002A9444 001d:
	??_C@_0BN@JFILGBOA@failed?5to?5take?5mapfile?5mutex?$AA@ (0000)
002A9468 005d:
	??_C@_0FN@JDPEKHN@failed?5to?5enumerate?5default?5play@ (0000)
002A94C8 002f:
	??_C@_0CP@HLIMDDAD@failed?5to?5enumerate?5default?5play@ (0000)
002A94F8 003a:
	??_C@_0DK@DJADJHI@failed?5to?5open?5saved?5game?5varian@ (0000)
002A9538 0041:
	??_C@_0EB@JGOFDCAH@failed?5to?5close?5saved?5game?5varia@ (0000)
002A957C 003a:
	??_C@_0DK@BMBCBOB@failed?5to?5read?5saved?5game?5varian@ (0000)
002A95B8 0024:
	??_C@_0CE@HBJEEKCP@checksum?5validation?5failed?5for?5?8@ (0000)
002A95DC 0032:
	??_C@_0DC@DDLLOFGC@z?3?2saved?2playlists?2default_playl@ (0000)
002A9610 0063:
	??_C@_0GD@NCNJDMEJ@failed?5to?5enumerate?5default?5play@ (0000)
002A9674 0035:
	??_C@_0DF@BKMKBGOO@failed?5to?5enumerate?5default?5play@ (0000)
002A96B0 0041:
	??_C@_0EB@LOHPMMKC@failed?5to?5open?5saved?5game?5player@ (0000)
002A96F8 0048:
	??_C@_0EI@MMPCHKBD@failed?5to?5close?5saved?5game?5playe@ (0000)
002A9740 0041:
	??_C@_0EB@IENAFBEL@failed?5to?5read?5saved?5game?5player@ (0000)
002A9784 003b:
	??_C@_0DL@BFKEJFIL@invalid?5profile?5index?5?$CI?$CD?$CFd?$CJ?5into@ (0000)
002A97C0 003c:
	??_C@_0DM@OADCLPDL@failed?5to?5retrieve?5entry?5?$CD?$CFd?5fro@ (0000)
002A97FC 003f:
	??_C@_0DP@DLGHLKCC@?$CImemory_unit_index?5?$DM?5NUMBER_OF_M@ (0000)
002A983C 003a:
	??_C@_0DK@OGOOCDBN@failed?5to?5update?5entry?5?$CD?$CFd?5from?5@ (0000)
002A9878 006a:
	??_C@_0GK@FLDAFANG@can?8t?5add?5new?5entry?5to?5memory?5un@ (0000)
002A98E4 0034:
	??_C@_0DE@BOBAHLH@failed?5to?5append?5entry?5to?5memory@ (0000)
002A9918 005a:
	??_C@_0FK@CBLOIFBL@?$CImemory_unit_index?5?$DM?5NUMBER_OF_M@ (0000)
002A9974 0025:
	??_C@_0CF@ICMEKOH@failed?5to?5close?5memory?5unit?5map?5@ (0000)
002A99A0 0047:
	??_C@_0EH@EHGNFLBB@failed?5to?5update?5memory?5unit?5map@ (0000)
002A99E8 001e:
	??_C@_0BO@DMCNAIOL@invalid?5saved?5game?5file?5index?$AA@ (0000)
002A9A08 0053:
	??_C@_0FD@OFFAAIOM@delete_enumerated_saved_game_fil@ (0000)
002A9A60 0049:
	??_C@_0EJ@CPHOBEMG@get_nth_entry_in_mapfile?$CI?$CJ?5faile@ (0000)
002A9AAC 0020:
	??_C@_0CA@PLOMKDDI@failed?5to?5mount?5memory?5unit?5?$CD?$CFd?$AA@ (0000)
002A9ACC 001e:
	??_C@_0BO@JHLCGEHJ@failed?5to?5unmount?5memory?5unit?$AA@ (0000)
002A9AEC 0025:
	??_C@_0CF@GEKEHDDN@remove_nth_entry_in_mapfile?$CI?$CJ?5fa@ (0000)
002A9B14 0033:
	??_C@_0DD@FHIHHPPI@XDeleteSaveGame?$CI?$CJ?5failed?4?4?4?5ghos@ (0000)
002A9B48 0051:
	??_C@_0FB@LLIKIIKK@failed?5to?5delete?5saved?5game?5file@ (0000)
002A9B9C 0022:
	??_C@_0CC@MOHEDOPG@get_nth_entry_in_mapfile?$CI?$CJ?5faile@ (0000)
002A9BC0 0076:
	??_C@_0HG@JEIAKKMC@XCreateSaveGame?$CI?$CJ?5failed?5in?5sync@ (0000)
002A9C38 005f:
	??_C@_0FP@OGGBMOOA@XDeleteSaveGame?$CI?$CJ?5failed?5to?5dele@ (0000)
002A9C98 0048:
	??_C@_0EI@PCDMOOIF@failed?5to?5update?5memory?5unit?5map@ (0000)
002A9CE0 005d:
	??_C@_0FN@JIPDDLNC@XDeleteSaveGame?$CI?$CJ?5failed?5to?5dele@ (0000)
002A9D40 0009:
	??_C@_08ECIHENCC@blam?4sav?$AA@ (0000)
002A9D4C 0009:
	??_C@_08GHGJBPHH@blam?4lst?$AA@ (0000)
002A9D58 0020:
	??_C@_0CA@NCAMAIFN@?$CB?$CCunknown?5enumerated?5file?5type?$CC?$AA@ (0000)
002A9D78 003a:
	??_C@_0DK@HNEGMBMN@ustrlen?$CIgame_display_name?$CJ?$DMMAXIM@ (0000)
002A9DB8 004a:
	??_C@_0EK@BBJPGEHI@unable?5to?5locate?5the?5specified?5p@ (0000)
002A9E04 0033:
	??_C@_0DD@BNFHLJIE@player?5profile?5pathname?5doesn?8t?5@ (0000)
002A9E38 001d:
	??_C@_0BN@JKJBLCOL@unknown?5saved?5game?5file?5type?$AA@ (0000)
002A9E58 000a:
	??_C@_09MIKGBNOJ@full_path?$AA@ (0000)
002A9E64 002b:
	??_C@_0CL@HFLHDNAO@XDeleteSaveGame?$CI?$CJ?5failed?5to?5dele@ (0000)
002A9E90 0032:
	??_C@_0DC@OIGHCDPJ@failed?5to?5open?5saved?5game?5file?5t@ (0000)
002A9EC4 0039:
	??_C@_0DJ@PLOPDBP@failed?5to?5close?5saved?5game?5file?5@ (0000)
002A9F00 0032:
	??_C@_0DC@NINLIEHA@failed?5to?5read?5saved?5game?5file?5t@ (0000)
002A9F38 0049:
	??_C@_0EJ@PPGMEHMB@checksum?5validation?5matched?5old?9@ (0000)
002A9F88 0092:
	??_C@_1JC@CCAHEHH@?$AAr?$AAa?$AAn?$AAd?$AAo?$AAm?$AA?5?$AAc?$AAr?$AAa?$AAp?$AA?5?$AAf?$AAo?$AAu?$AAn?$AAd?$AA?5?$AAb?$AAy@ (0000)
002AA01C 0026:
	??_C@_0CG@NOPIBAJM@failed?5to?5take?5saved?5game?5files?5@ (0000)
002AA048 00cf:
	??_C@_0MP@HJJDKJOC@?$CI?$CIplayer_index?$DN?$DNNONE?$CJ?5?$HM?$HM?5?$CI?$CIplaye@ (0000)
002AA118 0072:
	??_C@_0HC@GCPOIKMM@failed?5to?5create?5new?5saved?5game?5@ (0000)
002AA190 0047:
	??_C@_0EH@OCBAJOLB@XCreateSaveGame?$CI?$CJ?5failed?5to?5crea@ (0000)
002AA1D8 002c:
	??_C@_0CM@MKDBIJMP@failed?5to?5create?5empty?5saved?5gam@ (0000)
002AA208 0043:
	??_C@_0ED@GALBJMAL@append_entry_to_mapfile?$CI?$CJ?5failed@ (0000)
002AA24C 001c:
	??_C@_0BM@GNDIHMNA@profile_index?5?$DN?$DN?5file?4index?$AA@ (0000)
002AA268 0034:
	??_C@_0DE@CHNKGDLO@failed?5to?5write?5blank?5saved?5game@ (0000)
002AA29C 003b:
	??_C@_0DL@KDHECAOO@file_close?$CI?$CJ?5failed?5in?5create_en@ (0000)
002AA2D8 009a:
	??_C@_0JK@CBLIPINF@?$CIsaved_game_file_type?$DMNUMBER_OF_@ (0000)
00316934 0008:
	_data_00316934 (0000)
004D28D0 021c:
	_bss_004d28d0 (0000)
	_saved_game_files_globals (0100)
*/

/* ---------- headers */

#include "cseries/cseries.h"
#include "cseries/errors.h"
#include "bungie_net/common/thread.h"
#include "saved games/saved_game_files.h"
#include "input/input.h"
#include "memory/crc.h"
#include "tag_files/files.h"
#include "text/unicode.h"
#include "interface/ui_widget.h"
#include "interface/ui_widget_event_handler_functions.h"
#include "interface/player_ui.h"
#include "saved games/game_state.h"
#include "saved games/player_profile.h"
#include "saved games/playlist_profile.h"
#include "text/text_group.h"
#include "tag_files/tag_groups.h"
#include "halo_save_folder.h" /* port */
#include "../../port/runtime/include/halo_saved_game_names.h" /* port */
#include "saved_game_persist.h" /* port: the one writer of a profile's or a game type's file */
/* the saved game file checksum is an XDK content signature, and enumerated
   saved game metadata is created/deleted through the XDK save game API. */
#include <xtl.h>

/* ---------- constants */

enum
{
	SAVED_GAME_FILES_MUTEX_TIMEOUT = MILLISECONDS_PER_SECOND*SECONDS_PER_MINUTE*MINUTES_PER_HOUR
};

enum
{
	MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT = 100
};

enum
{
	MAXIMUM_SAVED_GAME_NAME_LENGTH = MAX_GAMENAME
};

enum
{
	NUMBER_OF_SUPPORTED_MEMORY_UNITS = 1
};

enum
{
	MEMORY_UNIT_ROOT_PATH_SIZE = 8
};

enum
{
	MAXIMUM_UNTITLED_SAVED_GAMES = 999
};

/* index of the "untitled saved game" name format inside
   ui\\saved_game_file_strings */
enum
{
	_saved_game_file_string_untitled_name_format = 2
};

enum
{
	MINIMUM_FREE_DISK_SPACE = 40*1024*1024
};

enum
{
	_saved_game_file_system_ok = 0,
	_saved_game_file_system_out_of_disk_space,
	_saved_game_file_system_too_many_saved_games,
	NUMBER_OF_SAVED_GAME_FILE_SYSTEM_CHECK_RESULTS
};

/* a saved game file is verified by checksumming the leading bytes of its profile
   block and comparing that against the signature stored immediately after them */
enum
{
	PLAYER_PROFILE_CHECKSUM_DATA_SIZE = 48,
	PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE = 104
};



/* ---------- macros */

/* an enumerated saved game file is identified by a packed profile index:
   [31] and [30] are flags, [27..16] the file index within the memory unit,
   [15..8] the memory unit and [3..0] the saved game file type. */
/* port: saved game folders with no file in them that one listing removes (enumerate_memory_units) */
#define MAXIMUM_EMPTY_SAVES_RECLAIMED 8
/* port: renames that were cut short that one listing looks at (enumerate_memory_units) */
#define MAXIMUM_RENAMES_FINISHED 8

#define SAVED_GAME_FILE_INDEX_BUILD(n, memory_unit_index, type) \
	(((((n)&0xFFF)<<8)|((memory_unit_index)&0xFF))<<8|((type)&0xF))

/* ---------- structures */

/* one record of a memory unit's mapfile; 0x206 bytes, written and read whole */
struct enumerated_saved_game_file
{
	char path[MAXIMUM_FILENAME_LENGTH+1];
	wchar_t display_name[MAX_GAMENAME];
	short type;
	short index;
	boolean read_only;
	boolean valid;
};

typedef char verify_enumerated_saved_game_file_size[
	sizeof(struct enumerated_saved_game_file) == 0x206 ? 1 : -1];

struct saved_game_files_globals
{
	struct file_reference memory_unit_mapfile;
	struct mutex_reference *general_mutex;
	struct mutex_reference *mapfile_mutex;
	short next_enumerated_profile_index;
	boolean initialized;
	boolean memory_units_dirty;
	boolean enumeration_in_progress;
};

typedef char verify_saved_game_files_globals_memory_units_dirty_offset[
	offsetof(struct saved_game_files_globals, memory_units_dirty) == 0x117 ? 1 : -1];
typedef char verify_saved_game_files_globals_size[
	sizeof(struct saved_game_files_globals) == 0x11C ? 1 : -1];

/* ---------- prototypes */

/* port */
static long create_enumerated_saved_game_file_locked(
	word saved_game_file_type,
	short local_player_index,
	wchar_t *display_name,
	const void *first_block);
static boolean find_and_create_directory_if_necessary(
	char const *path);
static boolean enumerate_saved_game_file(
	struct enumerated_saved_game_file *file);
static boolean enumerate_saved_game_files_start(
	word memory_unit);
static boolean enumerate_mapfile_start(
	word memory_unit_index);
static boolean enumerate_mapfile_end(
	word memory_unit_index);
static boolean enumerate_saved_game_file_from_mapfile(
	struct enumerated_saved_game_file *file);
static long count_enumerated_profiles_in_mapfile(
	word memory_unit_index);
static long build_saved_game_file_index(
	long type,
	long memory_unit_index,
	long n,
	boolean read_only,
	boolean valid);
static boolean enumerate_saved_game_files_end(
	word memory_unit);
static short enumerate_default_playlist_profiles(
	void);
static short enumerate_default_player_profiles(
	void);
static boolean get_nth_entry_in_mapfile(
	word memory_unit_index,
	word n,
	struct enumerated_saved_game_file *file);
static boolean set_nth_entry_in_mapfile(
	word memory_unit_index,
	word n,
	struct enumerated_saved_game_file *file);
static boolean remove_nth_entry_in_mapfile(
	word memory_unit_index,
	word n,
	long deleted_index);
static boolean append_entry_to_mapfile(
	word memory_unit_index,
	struct enumerated_saved_game_file *file,
	long *profile_index);
static void enumerate_memory_units(
	void);
static boolean saved_game_files_take_mapfile_mutex(
	void);
static void saved_game_files_release_mapfile_mutex(
	void);
static short enumerate_default_profiles(
	void);

/* ---------- globals */

/* only the hard drive is supported by this build */
static wchar_t *memory_unit_root_path[NUMBER_OF_SUPPORTED_MEMORY_UNITS] =
{
	L"u:\\"
};

static char *memory_unit_mapfile_path[NUMBER_OF_SUPPORTED_MEMORY_UNITS] =
{
	"z:\\saved\\hdmu.map"
};

static wchar_t saved_game_file_display_name[MAX_GAMENAME];

struct saved_game_files_globals saved_game_files_globals = {0};

/* ---------- public code */

void saved_game_files_initialize(
	void)
{
	if (!find_and_create_directory_if_necessary("z:\\saved"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved");
	}

	if (!find_and_create_directory_if_necessary("z:\\saved\\player_profiles"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved\\player_profiles");
	}

	if (!find_and_create_directory_if_necessary("z:\\saved\\player_profiles\\default_profile"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved\\player_profiles\\default_profile");
	}

	if (!find_and_create_directory_if_necessary("z:\\saved\\playlists"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved\\playlists");
	}

	if (!find_and_create_directory_if_necessary("z:\\saved\\playlists\\default_playlist"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved\\playlists\\default_playlist");
	}

	if (!find_and_create_directory_if_necessary("z:\\saved\\recordings"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved\\recordings");
	}

	if (!find_and_create_directory_if_necessary("z:\\saved\\recordings\\last_recording"))
	{
		error(_error_silent, "failed to find/create '%s' directory", "z:\\saved\\recordings\\last_recording");
	}

	csmemset(&saved_game_files_globals, 0, sizeof(struct saved_game_files_globals));
	saved_game_files_globals.memory_units_dirty = TRUE;
	saved_game_files_globals.general_mutex = NULL;
	saved_game_files_globals.mapfile_mutex = NULL;

	saved_game_files_globals.initialized =
		create_mutex(&saved_game_files_globals.general_mutex) &&
		create_mutex(&saved_game_files_globals.mapfile_mutex);

	match_vassert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		191,
		saved_game_files_globals.initialized,
		"failed to initialize saved game files");

	player_profiles_initialize();
	playlist_profiles_initialize();

	return;
}

void saved_game_files_dispose(
	void)
{
	if (saved_game_files_globals.general_mutex)
	{
		dispose_mutex(saved_game_files_globals.general_mutex);
		saved_game_files_globals.general_mutex = NULL;
	}

	if (saved_game_files_globals.mapfile_mutex)
	{
		dispose_mutex(saved_game_files_globals.mapfile_mutex);
		saved_game_files_globals.mapfile_mutex = NULL;
	}

	player_profiles_dispose();
	playlist_profiles_dispose();
	saved_game_files_globals.initialized = FALSE;

	return;
}

boolean saved_game_file_close(
	struct file_reference *saved_game_file,
	long profile_index)
{
	long type = SAVED_GAME_FILE_INDEX_TYPE(profile_index);
	long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
	long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);
	boolean success;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		603,
		memory_unit==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		606,
		saved_game_file);
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		607,
		(type >= 0) && (type < NUMBER_OF_SAVED_GAME_FILE_TYPES));
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		608,
		(memory_unit >= 0) && (memory_unit < NUMBER_OF_MEMORY_UNITS));
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		609,
		(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT));

	success = file_close(saved_game_file) && (memory_unit==_memory_unit_hard_drive);

	return success;
}

word saved_game_file_get_type(
	long profile_index)
{
	return SAVED_GAME_FILE_INDEX_TYPE(profile_index);
}

void saved_game_files_notify_memory_units_changed(
	void)
{
	saved_game_files_globals.memory_units_dirty = TRUE;

	return;
}

boolean saved_game_files_take_mutex(
	void)
{
	return take_mutex(saved_game_files_globals.general_mutex, SAVED_GAME_FILES_MUTEX_TIMEOUT);
}

void saved_game_files_release_mutex(
	void)
{
	release_mutex(saved_game_files_globals.general_mutex);

	return;
}

short saved_game_perform_file_system_checks(
	void)
{
	ULARGE_INTEGER free_bytes_available;
	char root_path[MEMORY_UNIT_ROOT_PATH_SIZE];
	ULARGE_INTEGER total_number_of_free_bytes;
	ULARGE_INTEGER total_number_of_bytes;
	XGAME_FIND_DATA find_data;
	short result = _saved_game_file_system_ok;

	if (GetDiskFreeSpaceEx(
			wide_to_ascii(memory_unit_root_path[_memory_unit_hard_drive], root_path, sizeof(root_path)),
			&free_bytes_available,
			&total_number_of_bytes,
			&total_number_of_free_bytes) &&
		free_bytes_available.QuadPart < MINIMUM_FREE_DISK_SPACE)
	{
		result = _saved_game_file_system_out_of_disk_space;
	}
	else
	{
		HANDLE find_handle = XFindFirstSaveGame(
			wide_to_ascii(memory_unit_root_path[_memory_unit_hard_drive], root_path, sizeof(root_path)),
			&find_data);
		unsigned long number_of_saved_games = 1;

		if (find_handle != INVALID_HANDLE_VALUE)
		{
			do
			{
				if (number_of_saved_games >= MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
				{
					break;
				}

				number_of_saved_games++;
			}
			while ((boolean)XFindNextSaveGame(find_handle, &find_data) == TRUE);

			if (!XFindClose(find_handle))
			{
				error(_error_silent, "XFindClose() failed");
			}

			if (number_of_saved_games >= MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
			{
				result = _saved_game_file_system_too_many_saved_games;
			}
		}
	}

	return result;
}

boolean saved_game_file_name_unique(
	wchar_t const *name)
{
	char save_game_directory[MAXIMUM_FILENAME_LENGTH+1];
	char root_path[MEMORY_UNIT_ROOT_PATH_SIZE];
	boolean unique = FALSE;

	if (name && name[0] &&
		XCreateSaveGame(
			wide_to_ascii(memory_unit_root_path[_memory_unit_hard_drive], root_path, sizeof(root_path)),
			name,
			OPEN_EXISTING,
			0,
			save_game_directory,
			sizeof(save_game_directory)))
	{
		unique = TRUE;
	}

	return unique;
}

void saved_game_file_remember_player1_last_used_profile_directory(
	char const *directory_path)
{
	struct file_reference file;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1050,
		directory_path);

	if (file_reference_create_from_path(&file, "z:\\lastprof.txt", FALSE) &&
		file_create(&file) &&
		file_open(&file, FLAG(_permission_write_bit)))
	{
		if (!file_write(&file, MAXIMUM_FILENAME_LENGTH+1, directory_path))
		{
			error(_error_silent, "failed to write to '%s'", "z:\\lastprof.txt");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open '%s'", "z:\\lastprof.txt");
	}

	return;
}

boolean saved_game_file_retrieve_player1_last_used_profile_directory(
	char *directory_path)
{
	struct file_reference file;
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1076,
		directory_path);

	if (file_reference_create_from_path(&file, "z:\\lastprof.txt", FALSE) &&
		file_open(&file, FLAG(_permission_read_bit)))
	{
		success = file_read(&file, MAXIMUM_FILENAME_LENGTH+1, directory_path);

		if (!success)
		{
			error(_error_silent, "failed to read from '%s'", "z:\\lastprof.txt");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open '%s'", "z:\\lastprof.txt");
	}

	directory_path[MAXIMUM_FILENAME_LENGTH] = 0;

	return success;
}

void saved_game_file_remember_last_used_multiplayer_variant_directory(
	char const *directory_path)
{
	struct file_reference file;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1102,
		directory_path);

	if (file_reference_create_from_path(&file, "z:\\lastmpvr.txt", FALSE) &&
		file_create(&file) &&
		file_open(&file, FLAG(_permission_write_bit)))
	{
		if (!file_write(&file, MAXIMUM_FILENAME_LENGTH+1, directory_path))
		{
			error(_error_silent, "failed to write to '%s'", "z:\\lastmpvr.txt");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open '%s'", "z:\\lastmpvr.txt");
	}

	return;
}

boolean saved_game_file_retrieve_last_used_multiplayer_variant_directory(
	char *directory_path)
{
	struct file_reference file;
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1128,
		directory_path);

	if (file_reference_create_from_path(&file, "z:\\lastmpvr.txt", FALSE) &&
		file_open(&file, FLAG(_permission_read_bit)))
	{
		success = file_read(&file, MAXIMUM_FILENAME_LENGTH+1, directory_path);

		if (!success)
		{
			error(_error_silent, "failed to read from '%s'", "z:\\lastmpvr.txt");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open '%s'", "z:\\lastmpvr.txt");
	}

	directory_path[MAXIMUM_FILENAME_LENGTH] = 0;

	return success;
}

void saved_game_file_remember_last_used_multiplayer_map(
	char const *map_name)
{
	struct file_reference file;
	/* port: the name in a buffer of the size written (callers' may be
	smaller: the menus' map list's are 64 bytes), the rest zeros */
	char name[MAXIMUM_FILENAME_LENGTH+1];

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1207,
		map_name);
	csmemset(name, 0, sizeof(name));
	csstrncpy(name, map_name, sizeof(name) - 1);

	if (file_reference_create_from_path(&file, "z:\\lastmpmp.txt", FALSE) &&
		file_create(&file) &&
		file_open(&file, FLAG(_permission_write_bit)))
	{
		if (!file_write(&file, MAXIMUM_FILENAME_LENGTH+1, name))
		{
			error(_error_silent, "failed to write to '%s'", "z:\\lastmpmp.txt");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open '%s'", "z:\\lastmpmp.txt");
	}

	return;
}

boolean saved_game_file_retrieve_last_used_multiplayer_map(
	char *map_name)
{
	struct file_reference file;
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1233,
		map_name);

	if (file_reference_create_from_path(&file, "z:\\lastmpmp.txt", FALSE) &&
		file_open(&file, FLAG(_permission_read_bit)))
	{
		success = file_read(&file, MAXIMUM_FILENAME_LENGTH+1, map_name);

		if (!success)
		{
			error(_error_silent, "failed to read from '%s'", "z:\\lastmpmp.txt");
		}

		file_close(&file);
	}
	else
	{
		error(_error_silent, "failed to open '%s'", "z:\\lastmpmp.txt");
	}

	map_name[MAXIMUM_FILENAME_LENGTH] = 0;

	return success;
}

void saved_game_file_generate_checksum(
	void const *buffer,
	word buffer_size,
	XCALCSIG_SIGNATURE *checksum)
{
	HANDLE signature;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1259,
		buffer);

	signature = XCalculateSignatureBegin(0);

	if (signature != INVALID_HANDLE_VALUE)
	{
		if (XCalculateSignatureUpdate(signature, buffer, buffer_size))
		{
			error(_error_silent, "XCalculateSignatureUpdate() failed");
		}

		if (XCalculateSignatureEnd(signature, checksum))
		{
			error(_error_silent, "XCalculateSignatureEnd() failed");
		}
	}
	else
	{
		error(_error_silent, "XCalculateSignatureBegin() failed");
	}

	return;
}

static boolean saved_game_files_take_mapfile_mutex(
	void)
{
	return take_mutex(saved_game_files_globals.mapfile_mutex, SAVED_GAME_FILES_MUTEX_TIMEOUT);
}

static void saved_game_files_release_mapfile_mutex(
	void)
{
	release_mutex(saved_game_files_globals.mapfile_mutex);

	return;
}

wchar_t *saved_game_file_get_display_name(
	long profile_index)
{
	struct enumerated_saved_game_file file;
	long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
	long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		299,
		memory_unit==_memory_unit_hard_drive);

	saved_game_file_display_name[0] = 0;

	if ((memory_unit >= 0) && (memory_unit < NUMBER_OF_MEMORY_UNITS) &&
		(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT))
	{
		if (get_nth_entry_in_mapfile(memory_unit, n, &file))
		{
			ustrncpy(saved_game_file_display_name, file.display_name, MAX_GAMENAME-1);
			saved_game_file_display_name[MAX_GAMENAME-1] = 0;
		}
	}
	else
	{
		error(_error_silent, "invalid saved game file index");
	}

	return saved_game_file_display_name;
}

boolean saved_game_file_open(
	struct file_reference *saved_game_file,
	long profile_index)
{
	struct enumerated_saved_game_file file;
	long type = SAVED_GAME_FILE_INDEX_TYPE(profile_index);
	long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
	long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);
	boolean success;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		577,
		memory_unit==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		580,
		saved_game_file);
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		581,
		(type >= 0) && (type < NUMBER_OF_SAVED_GAME_FILE_TYPES));
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		582,
		(memory_unit >= 0) && (memory_unit < NUMBER_OF_MEMORY_UNITS));
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		583,
		(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT));

	success = get_nth_entry_in_mapfile(memory_unit, n, &file) &&
		file_reference_create_from_path(saved_game_file, file.path, FALSE) &&
		(memory_unit==_memory_unit_hard_drive) &&
		file_open(saved_game_file, FLAG(_permission_read_bit)|FLAG(_permission_write_bit));

	return success;
}

/* port: see saved_game_files.h. The game wrote the block into the open file at offset 0, which an app ended
at that moment left half old and half new; the file is replaced whole instead, and needs no handle. */
boolean saved_game_file_write_block(
	long profile_index,
	const void *block)
{
	struct enumerated_saved_game_file file;
	long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
	long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);

	return block &&
		(memory_unit==_memory_unit_hard_drive) &&
		(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT) &&
		get_nth_entry_in_mapfile((word)memory_unit, (word)n, &file) &&
		saved_game_persist_replace_file(file.path, block, SAVED_GAME_FILE_BLOCK_SIZE);
}

/* port: a profile may have no saved game (one put back after the system purged it, or downloaded, has none) */
static boolean copy_saved_game_if_any(
	const char *from_path,
	const char *to_path)
{
	return (GetFileAttributesA(from_path) == (DWORD)-1 && GetLastError() == ERROR_FILE_NOT_FOUND) ||
		saved_game_persist_copy_file(from_path, to_path);
}

/* port: a rename writes the new name into the old folder's file, copies the folder's files to the new name's folder
and deletes the old one. An app ended in between left two profiles, and the rename could not be done again: its name
was taken. The name in the file, which is not its folder's, tells. The old folder goes when the new one has all of its
files, which finishes the rename; else the new one goes when it has nothing the old one does not, and the next save
renames again. Two folders that differ are two profiles (the name was taken when the player chose it): both stay.
Nothing that is in one folder alone is ever deleted. TRUE when a folder went, so the listing is out of date.
Not while a write is pending or running: what it is about to put in a folder is not there to compare, and a delete
withdraws it. A later listing finishes the rename. None can start between that check and the delete: a checkpoint is
saved only by the game's thread in a campaign level, where a listing is on that thread too or on a write thread whose
own write is pending, and a profile's or a game type's file is written under the files' mutex, which the listing holds. */
static boolean finish_rename_cut_short(
	const char *root_path,
	const wchar_t *old_name,
	const wchar_t *new_name)
{
	char old_directory[MAXIMUM_FILENAME_LENGTH+1];
	char new_directory[MAXIMUM_FILENAME_LENGTH+1];
	const wchar_t *spare = NULL;

	if (saved_game_persist_writes_pending())
	{
		return FALSE;
	}
	if (XCreateSaveGame(root_path, old_name, OPEN_EXISTING, 0, old_directory, sizeof(old_directory)) ||
		XCreateSaveGame(root_path, new_name, OPEN_EXISTING, 0, new_directory, sizeof(new_directory)) ||
		!csstrcmp(old_directory, new_directory))
	{
		return FALSE;
	}
	if (halo_save_folder_is_copied(old_directory, new_directory))
	{
		spare = old_name;
	}
	else if (halo_save_folder_is_copied(new_directory, old_directory))
	{
		spare = new_name;
	}
	if (!spare)
	{
		return FALSE;
	}
	error(_error_silent, "removing the spare saved game folder of a rename that was cut short");
	return !XDeleteSaveGame(root_path, spare);
}

boolean synchronize_metadata_display_name_with_profile_name(
	long profile_index,
	wchar_t *game_display_name)
{
	struct enumerated_saved_game_file file;
	boolean success = TRUE;
	long type = SAVED_GAME_FILE_INDEX_TYPE(profile_index);
	long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
	long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		774,
		memory_unit==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		777,
		(type >= 0) && (type < NUMBER_OF_SAVED_GAME_FILE_TYPES));
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		778,
		(memory_unit >= 0) && (memory_unit < NUMBER_OF_MEMORY_UNITS));
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		779,
		(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT));

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		781,
		ustrlen(game_display_name)<MAXIMUM_SAVED_GAME_NAME_LENGTH);

	if (get_nth_entry_in_mapfile(memory_unit, n, &file))
	{
		if ((game_display_name != NULL) && (game_display_name[0] != 0) &&
			ustrcmp(file.display_name, game_display_name))
		{
			if (memory_unit == _memory_unit_hard_drive)
			{
				char root_path[MEMORY_UNIT_ROOT_PATH_SIZE] = {0};
				char save_game_directory[MAXIMUM_FILENAME_LENGTH+1] = {0};
				unsigned long created = XCreateSaveGame(
					wide_to_ascii(memory_unit_root_path[memory_unit], root_path, sizeof(root_path)),
					game_display_name,
					CREATE_NEW,
					0,
					save_game_directory,
					sizeof(save_game_directory));

				if (!created)
				{
					char new_path[MAXIMUM_FILENAME_LENGTH+1];

					switch (file.type)
					{
						case _saved_game_file_type_player_profile:
						{
							char old_persistent_storage_path[MAXIMUM_FILENAME_LENGTH+1];
							char new_persistent_storage_path[MAXIMUM_FILENAME_LENGTH+1];
							char *filename;

							_snprintf(new_path, MAXIMUM_FILENAME_LENGTH, "%s%s", save_game_directory, "blam.sav");
							new_path[MAXIMUM_FILENAME_LENGTH] = 0;
							/* port: both copies go through the one writer of these files (the game's CopyFileA
							wrote each new file in place, with no sync: an app ended there left a short profile
							or a short saved game under the new name) */
							success = saved_game_persist_copy_file(file.path, new_path);

							if (success == TRUE)
							{
								csstrncpy(old_persistent_storage_path, file.path, MAXIMUM_FILENAME_LENGTH);
								old_persistent_storage_path[MAXIMUM_FILENAME_LENGTH] = 0;
								filename = strstr(old_persistent_storage_path, "blam.sav");

								if (filename)
								{
									*filename = 0;
									csstrncat(old_persistent_storage_path,
										game_state_get_persistent_storage_filename(), MAXIMUM_FILENAME_LENGTH);
									old_persistent_storage_path[MAXIMUM_FILENAME_LENGTH] = 0;
									_snprintf(new_persistent_storage_path, MAXIMUM_FILENAME_LENGTH, "%s%s",
										save_game_directory, game_state_get_persistent_storage_filename());
									success = copy_saved_game_if_any(
										old_persistent_storage_path, new_persistent_storage_path);
									/* port: and the one set aside (game_state_xbox.c), which the game does not have */
									if (success == TRUE)
									{
										csstrncat(old_persistent_storage_path, SAVED_GAME_ASIDE_SUFFIX, MAXIMUM_FILENAME_LENGTH);
										csstrncat(new_persistent_storage_path, SAVED_GAME_ASIDE_SUFFIX, MAXIMUM_FILENAME_LENGTH);
										success = copy_saved_game_if_any(
											old_persistent_storage_path, new_persistent_storage_path);
									}
								}
								else
								{
									success = FALSE;
								}
							}
							break;
						}

						case _saved_game_file_type_game_variant:
							_snprintf(new_path, MAXIMUM_FILENAME_LENGTH, "%s%s", save_game_directory, "blam.lst");
							new_path[MAXIMUM_FILENAME_LENGTH] = 0;
							success = saved_game_persist_copy_file(file.path, new_path); /* port: as above */
							break;

						default:
							match_assert(
								"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
								835,
								!"unknown enumerated file type");
							success = FALSE;
							break;
					}

					if (success == TRUE)
					{
						if (XDeleteSaveGame(root_path, file.display_name))
						{
							error(_error_silent, "XDeleteSaveGame() failed to delete old saved game metadata in rename_metadata_display_name()");
						}

						csstrncpy(file.path, new_path, MAXIMUM_FILENAME_LENGTH);
						file.path[MAXIMUM_FILENAME_LENGTH] = 0;
						ustrncpy(file.display_name, game_display_name, MAXIMUM_SAVED_GAME_NAME_LENGTH-1);
						file.display_name[MAXIMUM_SAVED_GAME_NAME_LENGTH-1] = 0;

						if (!set_nth_entry_in_mapfile(memory_unit, n, &file))
						{
							error(_error_silent, "failed to update memory unit mapfile after renaming saved game metadata");
						}
					}
					else if (!success)
					{
						if (XDeleteSaveGame(root_path, game_display_name))
						{
							error(_error_silent, "XDeleteSaveGame() failed to delete empty saved game metadata in rename_metadata_display_name()");
						}
					}
				}
				else
				{
					error(_error_silent, "XCreateSaveGame() failed in synchronize_metadata_display_name_with_profile_name() (maybe the name is already in use?)");
					/* port: a name in use is no failed save; a full disk is */
					if (created != ERROR_ALREADY_EXISTS)
					{
						saved_game_persist_note_failure();
					}
				}
			}
			else
			{
				error(_error_silent, "failed to mount memory unit #%d", memory_unit);
			}
		}
	}
	else
	{
		error(_error_silent, "get_nth_entry_in_mapfile() failed");
	}

	return success;
}

boolean saved_game_file_get_path_to_enclosing_directory(
	long profile_index,
	char *full_path)
{
	struct enumerated_saved_game_file file;
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		909,
		full_path);

	full_path[0] = 0;

	if (profile_index != NONE)
	{
		long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
		long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);

		match_assert(
			"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
			919,
			memory_unit==_memory_unit_hard_drive);

		if ((memory_unit >= 0) && (memory_unit < NUMBER_OF_MEMORY_UNITS) &&
			(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT))
		{
			if (get_nth_entry_in_mapfile(memory_unit, n, &file))
			{
				char const *filename = NULL;
				char *directory_end;

				if (file.type == _saved_game_file_type_player_profile)
				{
					filename = "blam.sav";
				}
				else if (file.type == _saved_game_file_type_game_variant)
				{
					filename = "blam.lst";
				}
				else
				{
					error(_error_silent, "unknown saved game file type");
				}

				if (filename)
				{
					csstrncpy(full_path, file.path, MAXIMUM_FILENAME_LENGTH);
					full_path[MAXIMUM_FILENAME_LENGTH] = 0;

					directory_end = strstr(full_path, filename);

					if (directory_end)
					{
						*directory_end = 0;
						success = TRUE;
					}
					else
					{
						error(_error_silent, "player profile pathname doesn't appear to be valid");
						full_path[0] = 0;
					}
				}
			}
			else
			{
				error(_error_silent, "unable to locate the specified player profile file in memory unit mapfile");
			}
		}
		else
		{
			error(_error_silent, "invalid saved game file index");
		}
	}

	return success;
}

static boolean set_nth_entry_in_mapfile(
	word memory_unit_index,
	word n,
	struct enumerated_saved_game_file *file)
{
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2018,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2021,
		(memory_unit_index < NUMBER_OF_MEMORY_UNITS) && (file != NULL));

	if (saved_game_files_take_mapfile_mutex())
	{
		/* port: checked with the mapfile's mutex held, which a listing holds from its
		start to its end (enumerate_saved_game_files_start): a caller on another thread
		has waited for the listing by now, and only the listing's own thread can fail */
		match_assert(
			"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
			2020,
			!saved_game_files_globals.enumeration_in_progress);
		if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
				memory_unit_mapfile_path[memory_unit_index], FALSE) &&
			file_open(&saved_game_files_globals.memory_unit_mapfile, FLAG(_permission_write_bit)))
		{
			unsigned long mapfile_size = file_get_eof(&saved_game_files_globals.memory_unit_mapfile);
			unsigned long entry_offset = n*sizeof(struct enumerated_saved_game_file);

			if (mapfile_size%sizeof(struct enumerated_saved_game_file))
			{
				error(_error_silent, "memory unit mapfile for memory unit #%d is possibly corrupt", memory_unit_index);
			}

			if (entry_offset+sizeof(struct enumerated_saved_game_file) <= mapfile_size)
			{
				if (file_set_position(&saved_game_files_globals.memory_unit_mapfile, entry_offset) &&
					file_write(&saved_game_files_globals.memory_unit_mapfile, sizeof(struct enumerated_saved_game_file), file))
				{
					success = TRUE;
				}
				else
				{
					success = FALSE;
					error(_error_silent, "failed to update entry #%d from memory unit mapfile (#%d)", n, memory_unit_index);
				}
			}
			else
			{
				error(_error_silent, "invalid profile index (#%d) into memory unit #%d specified", n, memory_unit_index);
			}

			if (!file_close(&saved_game_files_globals.memory_unit_mapfile))
			{
				error(_error_silent, "failed to close memory unit mapfile for memory unit #%d", memory_unit_index);
				success = FALSE;
			}
		}
		else
		{
			error(_error_silent, "failed to open memory unit mapfile for memory unit #%d", memory_unit_index);
		}

		saved_game_files_release_mapfile_mutex();
	}
	else
	{
		error(_error_silent, "failed to take mapfile mutex");
	}

	return success;
}

static short enumerate_default_profiles(
	void)
{
	short number_of_playlist_files = enumerate_default_playlist_profiles();
	short number_of_player_profile_files = enumerate_default_player_profiles();

	return number_of_playlist_files+number_of_player_profile_files;
}

long create_enumerated_saved_game_file(
	word saved_game_file_type,
	short local_player_index,
	wchar_t *display_name)
{
	return create_enumerated_saved_game_file_with_block(saved_game_file_type, local_player_index, display_name, NULL);
}

/* port: the game's create_enumerated_saved_game_file, with the block the new file holds from the start
(first_block, SAVED_GAME_FILE_BLOCK_SIZE bytes; NULL is the game's blank block). The game made a blank file and
its caller then wrote the real record into it: an app ended between the two left a listed profile whose record
was all zeros. A new profile or game type is now one replacement, whole or not there. */
long create_enumerated_saved_game_file_with_block(
	word saved_game_file_type,
	short local_player_index,
	wchar_t *display_name,
	const void *first_block)
{
	long new_profile_index = NONE;

	/* The files' mutex is held from the listing to the new folder's file: a rename on a profile's write thread
	holds it too, so neither's listing meets the other's folder before its first file is in it (such a folder
	is removed by a listing, enumerate_memory_units). */
	if (saved_game_files_take_mutex())
	{
		new_profile_index = create_enumerated_saved_game_file_locked(saved_game_file_type, local_player_index,
			display_name, first_block);
		saved_game_files_release_mutex();
	}
	else
	{
		error(_error_silent, "failed to get saved game files mutex to create a saved game file");
	}

	return new_profile_index;
}

static long create_enumerated_saved_game_file_locked(
	word saved_game_file_type,
	short local_player_index,
	wchar_t *display_name,
	const void *first_block)
{
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	long new_profile_index = NONE;
	short file_system_check;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		332,
		(saved_game_file_type<NUMBER_OF_SAVED_GAME_FILE_TYPES) && ((local_player_index==NONE) || (local_player_index<MAXIMUM_GAMEPADS)) && (display_name != NULL));

	if (saved_game_files_globals.memory_units_dirty)
	{
		enumerate_memory_units();
	}

	file_system_check = saved_game_perform_file_system_checks();

	switch (file_system_check)
	{
		case _saved_game_file_system_out_of_disk_space:
			display_error_abort_to_dashboard_deferred(33, TRUE);
			break;

		case _saved_game_file_system_too_many_saved_games:
			display_error_abort_to_dashboard_deferred(34, TRUE);
			break;
	}

	if (file_system_check == _saved_game_file_system_ok)
	{
		long number_of_entries = count_enumerated_profiles_in_mapfile(_memory_unit_hard_drive);

		if (number_of_entries < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
		{
			char root_path[MEMORY_UNIT_ROOT_PATH_SIZE] = {0};
			char save_game_directory[MAXIMUM_FILENAME_LENGTH+1] = {0};

			unsigned long create_error = XCreateSaveGame(
					wide_to_ascii(memory_unit_root_path[_memory_unit_hard_drive], root_path, sizeof(root_path)),
					display_name,
					CREATE_NEW,
					0,
					save_game_directory,
					sizeof(save_game_directory));

			if (!create_error)
			{
				struct enumerated_saved_game_file file = {0};
				long profile_index;
				word checksum_data_size;

				ustrncpy(file.display_name, display_name, MAX_GAMENAME-1);
				file.type = saved_game_file_type;
				file.display_name[MAX_GAMENAME-1] = 0;
				file.index = number_of_entries;
				file.read_only = FALSE;
				file.valid = FALSE;

				switch (saved_game_file_type)
				{
					case _saved_game_file_type_player_profile:
						_snprintf(file.path, MAXIMUM_FILENAME_LENGTH, "%s%s", save_game_directory, "blam.sav");
						checksum_data_size = PLAYER_PROFILE_CHECKSUM_DATA_SIZE;
						game_state_create_persistent_storage(save_game_directory);
						break;

					case _saved_game_file_type_game_variant:
						_snprintf(file.path, MAXIMUM_FILENAME_LENGTH, "%s%s", save_game_directory, "blam.lst");
						checksum_data_size = PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE;
						break;

					default:
						file.type = NONE;
						break;
				}

				if (file.type != NONE)
				{
					/* port: the block arrives whole or the file is not made (the game created an empty file,
					opened it again and wrote, and listed the file whether or not the write worked) */
					if (first_block)
					{
						csmemcpy(block, first_block, sizeof(block));
					}
					else
					{
						csmemset(block, 0, sizeof(block));
						saved_game_file_generate_checksum(block, checksum_data_size,
							(XCALCSIG_SIGNATURE *)(block+checksum_data_size));
					}

					if (saved_game_persist_replace_file(file.path, block, sizeof(block)))
					{
						file.valid = TRUE;

						if (append_entry_to_mapfile(_memory_unit_hard_drive, &file, &profile_index))
						{
							match_assert(
								"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
								434,
								profile_index == file.index);

							new_profile_index = build_saved_game_file_index(saved_game_file_type,
								_memory_unit_hard_drive, file.index, file.read_only, file.valid);

							goto done;
						}
						else
						{
							error(_error_silent, "append_entry_to_mapfile() failed; deleting newly created meta data");
						}
					}
					else
					{
						error(_error_silent, "failed to create empty saved game file '" HOST_LOG_PRIVATE "'", file.path);
					}
				}

				if (XDeleteSaveGame(
						wide_to_ascii(memory_unit_root_path[_memory_unit_hard_drive], root_path, sizeof(root_path)),
						display_name))
				{
					error(_error_silent, "XDeleteSaveGame() failed... ghost meta data likely");
				}

				goto done;
			}
			else
			{
				error(_error_silent, "XCreateSaveGame() failed to create meta data for a new saved game file");
				/* port: told to the player (a name in use is not a failure to save) */
				if (create_error != ERROR_ALREADY_EXISTS)
					saved_game_persist_note_failure();
			}
		}
		else
		{
			error(_error_silent, "failed to create new saved game file because there are already the maximum number of game files on the hard drive");
			display_error_deferred(36, NONE, TRUE, FALSE);
		}
	}

done:
	return new_profile_index;
}

boolean delete_enumerated_saved_game_file(
	long profile_index)
{
	struct enumerated_saved_game_file file;
	boolean success = FALSE;

	if (saved_game_files_globals.memory_units_dirty)
	{
		error(_error_silent, "failed to delete saved game file because memory units have been inserted/removed");
	}
	else
	{
		long type = SAVED_GAME_FILE_INDEX_TYPE(profile_index);
		long memory_unit = SAVED_GAME_FILE_INDEX_MEMORY_UNIT(profile_index);
		long n = SAVED_GAME_FILE_INDEX_FILE_INDEX(profile_index);

		match_assert(
			"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
			495,
			memory_unit==_memory_unit_hard_drive);

		if ((type >= 0) && (type < NUMBER_OF_SAVED_GAME_FILE_TYPES) &&
			(memory_unit >= 0) && (memory_unit < NUMBER_OF_MEMORY_UNITS) &&
			(n >= 0) && (n < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT))
		{
			if (get_nth_entry_in_mapfile(memory_unit, n, &file))
			{
				char root_path[MEMORY_UNIT_ROOT_PATH_SIZE] = {0};

				/* only the hard drive is ever mounted in this build */
				success = (memory_unit == _memory_unit_hard_drive);

				if (success)
				{
					if (!TEST_FLAG(profile_index, _saved_game_file_index_read_only_bit))
					{
						if (XDeleteSaveGame(
								wide_to_ascii(memory_unit_root_path[memory_unit], root_path, sizeof(root_path)),
								file.display_name))
						{
							error(_error_silent, "XDeleteSaveGame() failed... ghost meta data likely");
							success = FALSE;
						}
					}

					if (!remove_nth_entry_in_mapfile(memory_unit, n, profile_index))
					{
						error(_error_silent, "remove_nth_entry_in_mapfile() failed");
						success = FALSE;
					}

					if (memory_unit != _memory_unit_hard_drive)
					{
						error(_error_silent, "failed to unmount memory unit");
					}
				}
				else
				{
					error(_error_silent, "failed to mount memory unit #%d", memory_unit);
				}
			}
			else
			{
				error(_error_silent, "get_nth_entry_in_mapfile() failed in delete_enumerated_saved_game_file()");
			}
		}
		else
		{
			error(_error_silent, "delete_enumerated_saved_game_file() failed because the game file index was invalid");
		}
	}

	reset_last_player1_profile_index();

	return success;
}

void saved_game_file_get_useable_untitled_profile_name(
	wchar_t *display_name)
{
	long string_list_index;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		705,
		display_name);

	display_name[0] = 0;

	string_list_index = tag_loaded(UNICODE_STRING_LIST_TAG, "ui\\saved_game_file_strings");

	if (string_list_index != NONE)
	{
		char root_path[MEMORY_UNIT_ROOT_PATH_SIZE] = {0};
		char save_game_directory[MAXIMUM_FILENAME_LENGTH+1] = {0};
		long index;

		wide_to_ascii(memory_unit_root_path[_memory_unit_hard_drive], root_path, sizeof(root_path));

		for (index = 0; index < MAXIMUM_UNTITLED_SAVED_GAMES; index++)
		{
			usnprintf(display_name, MAX_GAMENAME-1,
				ustring_format_checked(unicode_string_list_get_string(string_list_index, _saved_game_file_string_untitled_name_format), "d"),
				index+1);
			display_name[MAX_GAMENAME-1] = 0;

			if (XCreateSaveGame(root_path, display_name, OPEN_EXISTING, 0, save_game_directory, sizeof(save_game_directory)))
			{
				break;
			}
		}

		if (index == MAXIMUM_UNTITLED_SAVED_GAMES)
		{
			error(_error_silent, "%d untitled saved games! clean up your hard drive!!", MAXIMUM_UNTITLED_SAVED_GAMES);
			display_name[0] = 0;
		}
	}
	else
	{
		error(_error_silent, "unicode string lis tag '%s' not loaded", "ui\\saved_game_file_strings");
	}

	return;
}

void saved_game_files_enumerate_available_to_local_player_index(
	short player_index,
	word saved_game_file_type,
	word *number_of_profiles,
	long *player_profile_indices,
	boolean include_default_profiles)
{
	struct enumerated_saved_game_file file;
	long number_of_available_profiles = 0;
	word memory_unit_index = _memory_unit_hard_drive;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		236,
		((player_index==NONE) || ((player_index>=0) && (player_index<MAXIMUM_GAMEPADS))) && (saved_game_file_type<NUMBER_OF_SAVED_GAME_FILE_TYPES) && (number_of_profiles != NULL) && (player_profile_indices != NULL));

	if (take_mutex(saved_game_files_globals.general_mutex, SAVED_GAME_FILES_MUTEX_TIMEOUT))
	{
		long number_of_entries;

		if (saved_game_files_globals.memory_units_dirty)
		{
			enumerate_memory_units();
		}

		number_of_entries = count_enumerated_profiles_in_mapfile(memory_unit_index);
		if (saved_game_files_take_mapfile_mutex())
		{
			if (enumerate_mapfile_start(memory_unit_index))
			{
				long entry_index;

				for (entry_index = 0;
					number_of_available_profiles < *number_of_profiles && entry_index < number_of_entries;
					entry_index++)
				{
					if (!enumerate_saved_game_file_from_mapfile(&file))
					{
						break;
					}

					if (file.type == saved_game_file_type &&
						((include_default_profiles == TRUE) || !file.read_only))
					{
						player_profile_indices[number_of_available_profiles] =
							build_saved_game_file_index(saved_game_file_type, memory_unit_index,
								entry_index, file.read_only, file.valid);
						number_of_available_profiles++;
					}
				}

				enumerate_mapfile_end(memory_unit_index);
			}

			saved_game_files_release_mapfile_mutex();
		}
		else
		{
			error(_error_silent, "failed to take mapfile mutex");
		}

		release_mutex(saved_game_files_globals.general_mutex);
	}
	else
	{
		error(_error_silent, "failed to take saved game files mutex");
	}

	*number_of_profiles = number_of_available_profiles;

	return;
}

long saved_game_file_find_profile_index_for_directory_path(
	char const *directory_path,
	short type)
{
	struct enumerated_saved_game_file file;
	long profile_index = NONE;
	unsigned long directory_path_length;
	word memory_unit_index = _memory_unit_hard_drive;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1158,
		directory_path);

	directory_path_length = csstrlen(directory_path);

	if (take_mutex(saved_game_files_globals.general_mutex, SAVED_GAME_FILES_MUTEX_TIMEOUT))
	{
		if (saved_game_files_take_mapfile_mutex())
		{
			long number_of_entries = count_enumerated_profiles_in_mapfile(memory_unit_index);

			if (enumerate_mapfile_start(memory_unit_index))
			{
				long entry_index;

				for (entry_index = 0; entry_index < number_of_entries; entry_index++)
				{
					if (!enumerate_saved_game_file_from_mapfile(&file))
					{
						break;
					}

					if (file.type == type &&
						!_strnicmp(directory_path, file.path, directory_path_length))
					{
						profile_index = build_saved_game_file_index(type,
							memory_unit_index, entry_index, file.read_only, file.valid);
						break;
					}
				}

				enumerate_mapfile_end(memory_unit_index);
			}

			saved_game_files_release_mapfile_mutex();
		}
		else
		{
			error(_error_silent, "failed to take mapfile mutex");
		}

		release_mutex(saved_game_files_globals.general_mutex);
	}
	else
	{
		error(_error_silent, "failed to take save game files mutex");
	}

	return profile_index;
}

void saved_game_files_delete_all_custom_profiles(
	void)
{
	XGAME_FIND_DATA find_data;
	long number_of_enumerated_files = 0;
	unsigned long memory_unit_index;

	memory_unit_index = _memory_unit_hard_drive;

	while (memory_unit_index <= _memory_unit_hard_drive)
	{
		if (enumerate_saved_game_files_start(memory_unit_index))
		{
			if (memory_unit_index == _memory_unit_hard_drive)
			{
				char root_path[MEMORY_UNIT_ROOT_PATH_SIZE] = {0};
				HANDLE find_handle = XFindFirstSaveGame(
					wide_to_ascii(memory_unit_root_path[memory_unit_index], root_path, sizeof(root_path)),
					&find_data);

				if (find_handle != INVALID_HANDLE_VALUE)
				{
					do
					{
						if (number_of_enumerated_files >= MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
						{
							break;
						}

						if (XDeleteSaveGame(root_path, find_data.szSaveGameName))
						{
							error(_error_silent, "XDeleteSaveGame() failed to delete profile");
						}
					}
					while ((boolean)XFindNextSaveGame(find_handle, &find_data));

					if (!XFindClose(find_handle))
					{
						error(_error_silent, "XFindClose() failed");
					}
				}

				number_of_enumerated_files += enumerate_default_profiles();
			}

			enumerate_saved_game_files_end(memory_unit_index);
		}

		memory_unit_index++;
	}

	return;
}

static void enumerate_memory_units(
	void)
{
	wchar_t message[MAXIMUM_FILENAME_LENGTH+1];
	XGAME_FIND_DATA find_data;
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	struct file_reference saved_game_file;
	XCALCSIG_SIGNATURE checksum;
	HANDLE find_handle;
	unsigned long old_style_crc;
	unsigned long memory_unit_index = _memory_unit_hard_drive;
	long number_of_enumerated_files = 0;
	/* port: saved game folders found with neither file in them (see below) */
	wchar_t empty_save_names[MAXIMUM_EMPTY_SAVES_RECLAIMED][MAX_GAMENAME];
	long number_of_empty_saves = 0;
	/* port: files whose name is not their folder's (finish_rename_cut_short) */
	wchar_t renamed_from[MAXIMUM_RENAMES_FINISHED][MAX_GAMENAME];
	wchar_t renamed_to[MAXIMUM_RENAMES_FINISHED][MAX_GAMENAME];
	long number_of_renames = 0;
	boolean list_again = FALSE;

	while (memory_unit_index <= _memory_unit_hard_drive)
	{
		if (take_mutex(saved_game_files_globals.general_mutex, SAVED_GAME_FILES_MUTEX_TIMEOUT))
		{
			if (enumerate_saved_game_files_start(memory_unit_index))
			{
				if (memory_unit_index == _memory_unit_hard_drive)
				{
					char root_path[MEMORY_UNIT_ROOT_PATH_SIZE] = {0};
					find_handle = XFindFirstSaveGame(
						wide_to_ascii(memory_unit_root_path[memory_unit_index], root_path, sizeof(root_path)),
						&find_data);

					if (find_handle != INVALID_HANDLE_VALUE)
					{
						do
						{
							if (number_of_enumerated_files >= MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
							{
								break;
							}

							{
								struct enumerated_saved_game_file file = {0};
								word checksum_data_size;

								if (_snprintf(
										file.path,
										MAXIMUM_FILENAME_LENGTH,
										"%s%s",
										find_data.szSaveGameDirectory,
										"blam.sav") > 0 &&
									file_reference_create_from_path(&saved_game_file, file.path, FALSE) &&
									file_exists(&saved_game_file))
								{
									file.type = _saved_game_file_type_player_profile;
									checksum_data_size = PLAYER_PROFILE_CHECKSUM_DATA_SIZE;
								}
								else if (_snprintf(
										file.path,
										MAXIMUM_FILENAME_LENGTH,
										"%s%s",
										find_data.szSaveGameDirectory,
										"blam.lst") > 0 &&
									file_reference_create_from_path(&saved_game_file, file.path, FALSE) &&
									file_exists(&saved_game_file))
								{
									file.type = _saved_game_file_type_game_variant;
									checksum_data_size = PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE;
								}
								else
								{
									usnprintf(
										message,
										MAXIMUM_FILENAME_LENGTH,
										L"random crap found by XFindNextSaveGame(): display name= '%s' path= '%hs'",
										find_data.szSaveGameName,
										find_data.wfd.cFileName);
									message[MAXIMUM_FILENAME_LENGTH] = 0;
									/* BUG (preserved for exact matching): the message embeds the save's display name
									 * and file name and is passed as the format (January 0x5b4b00 +0x263 pushes the
									 * converted text as error's format), so a '%' in either is taken as a conversion.
									 * Reached for a saved-game directory holding neither blam.sav nor blam.lst; whether
									 * such a directory occurs is not shown. A corrected build should pass the text
									 * through "%s". Source-policy approval pending (2026-09-27 audit). */
									error(
										_error_silent,
										wide_to_ascii(message, (char *)message, sizeof(message)));
									file.type = NONE;
									/* port: a folder that holds nothing of the player's (halo_save_folder.h) is what an
									app ended while it made, renamed or deleted a profile leaves: it is never listed,
									and its name stays taken. It is removed once the search is over. A folder with
									any other file in it, a campaign's saved game above all, is left as it is. Nothing makes a folder here while this
									runs: a rename on a write thread and a new profile both hold this mutex. */
									if (number_of_empty_saves < MAXIMUM_EMPTY_SAVES_RECLAIMED &&
										halo_save_folder_holds_nothing(find_data.szSaveGameDirectory))
									{
										ustrncpy(empty_save_names[number_of_empty_saves], find_data.szSaveGameName, MAX_GAMENAME-1);
										empty_save_names[number_of_empty_saves][MAX_GAMENAME-1] = 0;
										number_of_empty_saves++;
									}
								}

								if (file.type != NONE)
								{
									ustrncpy(file.display_name, find_data.szSaveGameName, MAX_GAMENAME-1);
									file.display_name[MAX_GAMENAME-1] = 0;

									if (file_open(
											&saved_game_file,
											FLAG(_permission_read_bit)|FLAG(_permission_write_bit)))
									{
										if (file_read(&saved_game_file, sizeof(block), block))
										{
											saved_game_file_generate_checksum(block, checksum_data_size, &checksum);
											if (!csmemcmp(&checksum, block+checksum_data_size, sizeof(checksum)))
											{
												file.valid = TRUE;
											}
											else
											{
												error(_error_silent, "checksum validation failed for '" HOST_LOG_PRIVATE "'", file.path);
												crc_new(&old_style_crc);
												crc_checksum_buffer(&old_style_crc, block, checksum_data_size);
												if (!csmemcmp(&old_style_crc, block+checksum_data_size, sizeof(old_style_crc)))
												{
													error(_error_silent, "checksum validation matched old-style crc; updating saved game file '" HOST_LOG_PRIVATE "'", file.path);
													csmemcpy(block+checksum_data_size, &checksum, sizeof(checksum));
													/* port: replaced whole, not written into the open file */
													if (saved_game_persist_replace_file(file.path, block, sizeof(block)))
													{
														file.valid = TRUE;
													}
												}
											}
										}
										else
										{
											error(_error_silent, "failed to read saved game file to verify checksum");
										}

										if (!file_close(&saved_game_file))
										{
											error(_error_silent, "failed to close saved game file after verifying checksum");
										}
									}
									else
									{
										error(_error_silent, "failed to open saved game file to verify checksum");
									}

									/* port: a profile's and a game type's name (as long as each other's) are the first thing in their file */
									if (file.valid && number_of_renames < MAXIMUM_RENAMES_FINISHED &&
										((wchar_t *)block)[0] &&
										ustrncmp((wchar_t *)block, file.display_name, MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1))
									{
										ustrncpy(renamed_from[number_of_renames], file.display_name, MAX_GAMENAME-1);
										renamed_from[number_of_renames][MAX_GAMENAME-1] = 0;
										ustrncpy(renamed_to[number_of_renames], (wchar_t *)block, MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1);
										renamed_to[number_of_renames][MAXIMUM_PLAYER_PROFILE_NAME_LENGTH-1] = 0;
										number_of_renames++;
									}

									if (!enumerate_saved_game_file(&file))
									{
										break;
									}
									number_of_enumerated_files++;
								}
							}
						}
						while ((boolean)XFindNextSaveGame(find_handle, &find_data));

						if (!XFindClose(find_handle))
						{
							error(_error_silent, "XFindClose() failed");
						}

						/* port: the folders with neither file go, and their names are free again */
						while (number_of_empty_saves > 0)
						{
							number_of_empty_saves--;
							error(_error_silent, "removing a saved game folder that holds only its name");
							if (XDeleteSaveGame(root_path, empty_save_names[number_of_empty_saves]))
							{
								error(_error_silent, "XDeleteSaveGame() failed for a saved game folder with no file");
							}
						}
						while (number_of_renames > 0)
						{
							number_of_renames--;
							if (finish_rename_cut_short(root_path, renamed_from[number_of_renames], renamed_to[number_of_renames]))
							{
								list_again = TRUE;
							}
						}
					}

					number_of_enumerated_files += enumerate_default_profiles();
				}

				enumerate_saved_game_files_end(memory_unit_index);
			}

			release_mutex(saved_game_files_globals.general_mutex);
		}

		memory_unit_index++;
	}

	/* port: (ends: each time a folder is gone) */
	if (list_again)
	{
		enumerate_memory_units();
		return;
	}

	saved_game_files_globals.memory_units_dirty = FALSE;
	/* port: the order of the entries may have changed: the UI finds its cached profiles again by their paths */
	player_ui_post_saved_game_files_relisted();
	return;
}

void enumerate_memory_units_test(
	void)
{
	enumerate_memory_units();

	return;
}

/* ---------- private code */

static boolean find_and_create_directory_if_necessary(
	char const *path)
{
	struct file_reference directory;
	boolean success = TRUE;

	if (!file_reference_create_from_path(&directory, path, TRUE) ||
		(!file_exists(&directory) && !file_create(&directory)))
	{
		success = FALSE;
	}

	return success;
}

static boolean enumerate_saved_game_files_start(
	word memory_unit)
{
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1643,
		memory_unit==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1647,
		!saved_game_files_globals.enumeration_in_progress);

	/* port: the listing holds the mapfile's mutex until enumerate_saved_game_files_end.
	The launch's listing runs on its own thread while the menus draw, and a menu row that
	read a saved game's name then halted in get_nth_entry_in_mapfile; the readers and
	writers of the mapfile wait here instead (they take this mutex before anything else) */
	if (!saved_game_files_take_mapfile_mutex())
	{
		error(_error_silent, "failed to take mapfile mutex");
		saved_game_files_globals.next_enumerated_profile_index = NONE;
	}
	else if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
			memory_unit_mapfile_path[memory_unit], FALSE) &&
		file_create(&saved_game_files_globals.memory_unit_mapfile) &&
		file_open(&saved_game_files_globals.memory_unit_mapfile, FLAG(_permission_write_bit)))
	{
		saved_game_files_globals.next_enumerated_profile_index = 0;
		saved_game_files_globals.enumeration_in_progress = TRUE;
	}
	else
	{
		error(_error_silent, "failed to create/open memory unit mapfile for memory unit #%d", memory_unit);
		saved_game_files_globals.next_enumerated_profile_index = NONE;
		saved_game_files_release_mapfile_mutex();
	}

	return saved_game_files_globals.enumeration_in_progress;
}

static boolean enumerate_saved_game_files_end(
	word memory_unit)
{
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1669,
		memory_unit==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1671,
		saved_game_files_globals.enumeration_in_progress);

	if (!file_close(&saved_game_files_globals.memory_unit_mapfile))
	{
		error(_error_silent, "failed to close memory unit mapfile for memory unit #%d", memory_unit);
	}

	saved_game_files_globals.next_enumerated_profile_index = NONE;
	saved_game_files_globals.enumeration_in_progress = FALSE;
	/* port: taken in enumerate_saved_game_files_start */
	saved_game_files_release_mapfile_mutex();

	return TRUE;
}

static boolean enumerate_saved_game_file(
	struct enumerated_saved_game_file *file)
{
	boolean success;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1857,
		(saved_game_files_globals.enumeration_in_progress) && (saved_game_files_globals.next_enumerated_profile_index >= 0));

	if (saved_game_files_globals.next_enumerated_profile_index < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
	{
		file->index = saved_game_files_globals.next_enumerated_profile_index++;
		success = file_write(&saved_game_files_globals.memory_unit_mapfile, sizeof(struct enumerated_saved_game_file), file);
	}
	else
	{
		error(_error_silent, "the maximum number of game files have already been enumerated (time to clean up your hard drive and/or memory cards)");
		success = FALSE;
	}

	return success;
}

static boolean enumerate_mapfile_start(
	word memory_unit_index)
{
	boolean success;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1883,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1887,
		!saved_game_files_globals.enumeration_in_progress);

	if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
			memory_unit_mapfile_path[memory_unit_index], FALSE) &&
		file_open(&saved_game_files_globals.memory_unit_mapfile, FLAG(_permission_read_bit)))
	{
		unsigned long mapfile_size = file_get_eof(&saved_game_files_globals.memory_unit_mapfile);

		if (mapfile_size%sizeof(struct enumerated_saved_game_file))
		{
			error(_error_silent, "memory unit mapfile for memory unit #%d is possibly corrupt", memory_unit_index);
		}

		success = TRUE;
	}
	else
	{
		error(_error_silent, "failed to open memory unit mapfile for memory unit #%d", memory_unit_index);
		success = FALSE;
	}

	return success;
}

static boolean enumerate_mapfile_end(
	word memory_unit_index)
{
	boolean success;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1916,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1918,
		!saved_game_files_globals.enumeration_in_progress);
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1919,
		memory_unit_index < NUMBER_OF_MEMORY_UNITS);

	success = file_close(&saved_game_files_globals.memory_unit_mapfile);

	if (!success)
	{
		error(_error_silent, "enumerate_mapfile_end FAILED on memory unit #%d", memory_unit_index);
	}

	return success;
}

static boolean enumerate_saved_game_file_from_mapfile(
	struct enumerated_saved_game_file *file)
{
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1939,
		!saved_game_files_globals.enumeration_in_progress);
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1940,
		file);

	return file_read(&saved_game_files_globals.memory_unit_mapfile, sizeof(struct enumerated_saved_game_file), file);
}

static long count_enumerated_profiles_in_mapfile(
	word memory_unit_index)
{
	unsigned long mapfile_size;
	long number_of_entries;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2144,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2146,
		!saved_game_files_globals.enumeration_in_progress);
	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2147,
		memory_unit_index < NUMBER_OF_MEMORY_UNITS);

	if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
			memory_unit_mapfile_path[memory_unit_index], FALSE) &&
		file_get_size(&saved_game_files_globals.memory_unit_mapfile, &mapfile_size))
	{
		number_of_entries = mapfile_size/sizeof(struct enumerated_saved_game_file);
	}
	else
	{
		number_of_entries = 0;
	}

	return number_of_entries;
}

static long build_saved_game_file_index(
	long type,
	long memory_unit_index,
	long n,
	boolean read_only,
	boolean valid)
{
	long profile_index = SAVED_GAME_FILE_INDEX_BUILD(n, memory_unit_index, type);

	if (read_only == TRUE)
	{
		profile_index |= FLAG(_saved_game_file_index_read_only_bit);
	}

	if (valid == TRUE)
	{
		profile_index |= FLAG(_saved_game_file_index_valid_bit);
	}

	return profile_index;
}

static short enumerate_default_playlist_profiles(
	void)
{
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	char path[MAXIMUM_FILENAME_LENGTH+1];
	struct file_reference file;
	XCALCSIG_SIGNATURE checksum;
	short number_of_profiles = playlist_profile_number_of_default_profiles_on_disk();
	long string_list_index = tag_loaded(UNICODE_STRING_LIST_TAG, "ui\\default_multiplayer_game_setting_names");
	short profile_index = 0;

	if (string_list_index != NONE)
	{
		while (profile_index < number_of_profiles)
		{
			wchar_t *display_name = unicode_string_list_get_string(string_list_index, profile_index);

			_snprintf(path, MAXIMUM_FILENAME_LENGTH, "z:\\saved\\playlists\\default_playlist\\%02d\\blam.lst", profile_index);

			if (file_reference_create_from_path(&file, path, FALSE) && file_exists(&file))
			{
				struct enumerated_saved_game_file entry = {0};

				csstrncpy(entry.path, path, MAXIMUM_FILENAME_LENGTH);
				entry.path[MAXIMUM_FILENAME_LENGTH] = 0;
				ustrncpy(entry.display_name, display_name, MAX_GAMENAME-1);
				entry.display_name[MAX_GAMENAME-1] = 0;
				entry.type = _saved_game_file_type_game_variant;
				entry.read_only = TRUE;

				if (file_open(&file, FLAG(_permission_read_bit)))
				{
					if (file_read(&file, sizeof(block), block))
					{
						saved_game_file_generate_checksum(block, PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE, &checksum);

						if (!csmemcmp(&checksum, block+PLAYLIST_PROFILE_CHECKSUM_DATA_SIZE, sizeof(checksum)))
						{
							entry.valid = TRUE;
						}
						else
						{
							error(_error_silent, "checksum validation failed for '" HOST_LOG_PRIVATE "'", entry.path);
						}
					}
					else
					{
						error(_error_silent, "failed to read saved game variant file to verify checksum");
					}

					if (!file_close(&file))
					{
						error(_error_silent, "failed to close saved game variant file after verifying checksum");
					}
				}
				else
				{
					error(_error_silent, "failed to open saved game variant file to verify checksum");
				}

				if (!enumerate_saved_game_file(&entry))
				{
					error(_error_silent, "failed to enumerate default playlist file '" HOST_LOG_PRIVATE "'", path);
					break;
				}
			}

			profile_index++;
		}
	}
	else
	{
		error(_error_silent, "failed to enumerate default playlist files because their name string list tag was not loaded");
	}

	return profile_index;
}

static short enumerate_default_player_profiles(
	void)
{
	byte block[SAVED_GAME_FILE_BLOCK_SIZE];
	char path[MAXIMUM_FILENAME_LENGTH+1];
	struct file_reference file;
	XCALCSIG_SIGNATURE checksum;
	long string_list_index = tag_loaded(UNICODE_STRING_LIST_TAG, "ui\\shell\\strings\\default_player_profile_names");
	short profile_index = 0;

	if (string_list_index != NONE)
	{
		while (profile_index < NUMBER_OF_DEFAULT_PROFILES)
		{
			wchar_t *display_name = unicode_string_list_get_string(string_list_index, profile_index);

			_snprintf(path, MAXIMUM_FILENAME_LENGTH, "z:\\saved\\player_profiles\\default_profile\\%02d.sav", profile_index);

			if (file_reference_create_from_path(&file, path, FALSE) && file_exists(&file))
			{
				struct enumerated_saved_game_file entry = {0};

				csstrncpy(entry.path, path, MAXIMUM_FILENAME_LENGTH);
				entry.path[MAXIMUM_FILENAME_LENGTH] = 0;
				ustrncpy(entry.display_name, display_name, MAX_GAMENAME-1);
				entry.display_name[MAX_GAMENAME-1] = 0;
				entry.type = _saved_game_file_type_player_profile;
				entry.read_only = TRUE;

				if (file_open(&file, FLAG(_permission_read_bit)))
				{
					if (file_read(&file, sizeof(block), block))
					{
						saved_game_file_generate_checksum(block, PLAYER_PROFILE_CHECKSUM_DATA_SIZE, &checksum);

						if (!csmemcmp(&checksum, block+PLAYER_PROFILE_CHECKSUM_DATA_SIZE, sizeof(checksum)))
						{
							entry.valid = TRUE;
						}
						else
						{
							error(_error_silent, "checksum validation failed for '" HOST_LOG_PRIVATE "'", entry.path);
						}
					}
					else
					{
						error(_error_silent, "failed to read saved game player profile file to verify checksum");
					}

					if (!file_close(&file))
					{
						error(_error_silent, "failed to close saved game player profile file after verifying checksum");
					}
				}
				else
				{
					error(_error_silent, "failed to open saved game player profile file to verify checksum");
				}

				if (!enumerate_saved_game_file(&entry))
				{
					error(_error_silent, "failed to enumerate default player profile file '" HOST_LOG_PRIVATE "'", path);
					break;
				}
			}

			profile_index++;
		}
	}
	else
	{
		error(_error_silent, "failed to enumerate default player profile files because their name string list tag was not loaded");
	}

	return profile_index;
}

static boolean append_entry_to_mapfile(
	word memory_unit_index,
	struct enumerated_saved_game_file *file,
	long *profile_index)
{
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2081,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2084,
		(memory_unit_index < NUMBER_OF_MEMORY_UNITS) && (file != NULL) && (profile_index != NULL));

	if (saved_game_files_take_mapfile_mutex())
	{
		/* port: checked with the mapfile's mutex held, which a listing holds from its
		start to its end (enumerate_saved_game_files_start): a caller on another thread
		has waited for the listing by now, and only the listing's own thread can fail */
		match_assert(
			"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
			2083,
			!saved_game_files_globals.enumeration_in_progress);
		if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
				memory_unit_mapfile_path[memory_unit_index], FALSE) &&
			file_open(&saved_game_files_globals.memory_unit_mapfile, FLAG(_permission_write_bit)))
		{
			unsigned long mapfile_size = file_get_eof(&saved_game_files_globals.memory_unit_mapfile);
			long number_of_entries = mapfile_size/sizeof(struct enumerated_saved_game_file);
			unsigned long entry_offset = number_of_entries*sizeof(struct enumerated_saved_game_file);

			if (number_of_entries < MAXIMUM_ENUMERATED_SAVED_GAME_FILES_ANY_TYPE_PER_MEMORY_UNIT)
			{
				if (mapfile_size%sizeof(struct enumerated_saved_game_file))
				{
					error(_error_silent, "memory unit mapfile for memory unit #%d is possibly corrupt", memory_unit_index);
				}

				if (file_set_position(&saved_game_files_globals.memory_unit_mapfile, entry_offset) &&
					file_write(&saved_game_files_globals.memory_unit_mapfile, sizeof(struct enumerated_saved_game_file), file))
				{
					success = TRUE;
					*profile_index = number_of_entries;
				}
				else
				{
					success = FALSE;
					error(_error_silent, "failed to append entry to memory unit mapfile (#%d)", memory_unit_index);
				}
			}
			else
			{
				error(_error_silent, "can't add new entry to memory unit mapfile because the maximum number of profiles have already been added");
			}

			if (!file_close(&saved_game_files_globals.memory_unit_mapfile))
			{
				error(_error_silent, "failed to close memory unit mapfile for memory unit #%d", memory_unit_index);
				success = FALSE;
			}
		}
		else
		{
			error(_error_silent, "failed to open memory unit mapfile for memory unit #%d", memory_unit_index);
		}

		saved_game_files_release_mapfile_mutex();
	}
	else
	{
		error(_error_silent, "failed to take mapfile mutex");
	}

	return success;
}

static boolean remove_nth_entry_in_mapfile(
	word memory_unit_index,
	word n,
	long deleted_index)
{
	struct enumerated_saved_game_file file;
	unsigned long mapfile_size;
	unsigned long entry_offset = n*sizeof(struct enumerated_saved_game_file);
	unsigned long next_entry_offset;
	boolean success = FALSE;
	boolean entries_may_have_moved = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2170,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		2173,
		memory_unit_index < NUMBER_OF_MEMORY_UNITS);

	if (saved_game_files_take_mapfile_mutex())
	{
		/* port: checked with the mapfile's mutex held, which a listing holds from its
		start to its end (enumerate_saved_game_files_start): a caller on another thread
		has waited for the listing by now, and only the listing's own thread can fail */
		match_assert(
			"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
			2172,
			!saved_game_files_globals.enumeration_in_progress);
		if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
				memory_unit_mapfile_path[memory_unit_index], FALSE) &&
			file_get_size(&saved_game_files_globals.memory_unit_mapfile, &mapfile_size) &&
			mapfile_size >= entry_offset+sizeof(struct enumerated_saved_game_file) &&
			file_open(&saved_game_files_globals.memory_unit_mapfile, FLAG(_permission_read_bit)|FLAG(_permission_write_bit)))
		{
			success = file_set_position(&saved_game_files_globals.memory_unit_mapfile, entry_offset);

			next_entry_offset = entry_offset+sizeof(struct enumerated_saved_game_file);

			if (success == TRUE)
			{
				entries_may_have_moved = TRUE;
				while (next_entry_offset < mapfile_size)
				{
					if (!file_read_from_position(&saved_game_files_globals.memory_unit_mapfile,
							next_entry_offset, sizeof(struct enumerated_saved_game_file), &file) ||
						!file_write_to_position(&saved_game_files_globals.memory_unit_mapfile,
							entry_offset, sizeof(struct enumerated_saved_game_file), &file))
					{
						error(_error_silent, "failed to update memory unit mapfile after removing an enumerated file");
						success = FALSE;
						break;
					}

					next_entry_offset += sizeof(struct enumerated_saved_game_file);
					entry_offset += sizeof(struct enumerated_saved_game_file);
				}
			}

			if (success)
			{
				success = file_set_eof(&saved_game_files_globals.memory_unit_mapfile,
					mapfile_size-sizeof(struct enumerated_saved_game_file));
			}

			if (success)
			{
				/* port: the entries after it moved down: the game thread's local players follow. Posted under the
				mapfile mutex, so posts are single-producer and in the order the mapfile changed */
				player_ui_post_saved_game_file_deleted(deleted_index);
			}
			else if (entries_may_have_moved)
			{
				/* port: some entries moved down and the file did not shrink: no cached index can be trusted */
				player_ui_post_saved_game_files_unknown_change();
			}

			if (!file_close(&saved_game_files_globals.memory_unit_mapfile))
			{
				error(_error_silent, "failed to close memory unit map file");
				success = FALSE;
			}
		}

		saved_game_files_release_mapfile_mutex();
	}
	else
	{
		error(_error_silent, "failed to take mapfile mutex");
	}

	return success;
}

static boolean get_nth_entry_in_mapfile(
	word memory_unit_index,
	word n,
	struct enumerated_saved_game_file *file)
{
	boolean success = FALSE;

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1959,
		memory_unit_index==_memory_unit_hard_drive);

	match_assert(
		"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
		1962,
		(memory_unit_index < NUMBER_OF_MEMORY_UNITS) && (file != NULL));

	if (saved_game_files_take_mapfile_mutex())
	{
		/* port: checked with the mapfile's mutex held, which a listing holds from its
		start to its end (enumerate_saved_game_files_start): a caller on another thread
		has waited for the listing by now, and only the listing's own thread can fail */
		match_assert(
			"c:\\halo\\SOURCE\\saved games\\saved_game_files.c",
			1961,
			!saved_game_files_globals.enumeration_in_progress);
		if (file_reference_create_from_path(&saved_game_files_globals.memory_unit_mapfile,
				memory_unit_mapfile_path[memory_unit_index], FALSE) &&
			file_open(&saved_game_files_globals.memory_unit_mapfile, FLAG(_permission_read_bit)))
		{
			unsigned long mapfile_size = file_get_eof(&saved_game_files_globals.memory_unit_mapfile);
			unsigned long entry_offset = n*sizeof(struct enumerated_saved_game_file);

			if (mapfile_size%sizeof(struct enumerated_saved_game_file))
			{
				error(_error_silent, "memory unit mapfile for memory unit #%d is possibly corrupt", memory_unit_index);
			}

			if (entry_offset+sizeof(struct enumerated_saved_game_file) <= mapfile_size)
			{
				if (file_set_position(&saved_game_files_globals.memory_unit_mapfile, entry_offset) &&
					file_read(&saved_game_files_globals.memory_unit_mapfile, sizeof(struct enumerated_saved_game_file), file))
				{
					success = TRUE;
				}
				else
				{
					success = FALSE;
					error(_error_silent, "failed to retrieve entry #%d from memory unit mapfile (#%d)", n, memory_unit_index);
				}
			}
			else
			{
				error(_error_silent, "invalid profile index (#%d) into memory unit #%d specified", n, memory_unit_index);
			}

			if (!file_close(&saved_game_files_globals.memory_unit_mapfile))
			{
				error(_error_silent, "failed to close memory unit mapfile for memory unit #%d", memory_unit_index);
				success = FALSE;
			}
		}
		else
		{
			error(_error_silent, "failed to open memory unit mapfile for memory unit #%d", memory_unit_index);
		}

		saved_game_files_release_mapfile_mutex();
	}
	else
	{
		error(_error_silent, "failed to take mapfile mutex");
	}

	return success;
}

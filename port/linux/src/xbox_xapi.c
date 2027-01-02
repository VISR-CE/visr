/*
XBOX_XAPI.C

Xbox-specific XAPI services for the Linux build: launch information,
language, save game containers, content signatures, nicknames and the
controller/memory unit device interfaces.

Save games follow the Xbox layout: each save is a directory
<root>\UDATA\<id>\ whose display name is kept in SaveMeta.xbx. Content
signatures are SHA-1 digests keyed with a fixed title key, which is what the
game needs (a stable, content-dependent signature it can verify later).

There is no controller backend yet: no gamepad or memory unit is ever
reported as inserted, so the game runs with no input devices.
*/

#include "platform.h"
#include "port_config.h"
#include "halo_save_folder.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

/* ---------- launch and system settings */

DWORD WINAPI XGetLaunchInfo(PDWORD launch_data_type, PLAUNCH_DATA launch_data)
{
	/* launched from the "dashboard": no title-specific launch data */
	if (launch_data_type)
		*launch_data_type = LDT_FROM_DASHBOARD;
	if (launch_data)
		memset(launch_data, 0, sizeof(*launch_data));
	return ERROR_SUCCESS;
}

DWORD WINAPI XLaunchNewImageA(LPCSTR image_path, PLAUNCH_DATA launch_data)
{
	(void)launch_data;
	/* On the Xbox this reboots into another executable and never returns */
	platform_log("XLaunchNewImage(\"" HOST_LOG_PRIVATE "\"): exiting", image_path ? image_path : "(dashboard)");
	exit(EXIT_SUCCESS);
}

DWORD WINAPI XGetLanguage(void)
{
	const char *language = config_string("game.language");

	if (*language)
	{
		if (!strncmp(language, "ja", 2)) return XC_LANGUAGE_JAPANESE;
		if (!strncmp(language, "de", 2)) return XC_LANGUAGE_GERMAN;
		if (!strncmp(language, "fr", 2)) return XC_LANGUAGE_FRENCH;
		if (!strncmp(language, "es", 2)) return XC_LANGUAGE_SPANISH;
		if (!strncmp(language, "it", 2)) return XC_LANGUAGE_ITALIAN;
	}
	return XC_LANGUAGE_ENGLISH;
}

/* ---------- save games */

#define SAVE_DATA_DIRECTORY "UDATA"
#define SAVE_META_FILE "SaveMeta.xbx"

static unsigned long long save_name_hash(LPCWSTR name)
{
	/* FNV-1a over the UTF-16 code units */
	unsigned long long hash = 1469598103934665603ULL;

	for (; *name; name++)
	{
		hash ^= (unsigned long long)*name;
		hash *= 1099511628211ULL;
	}
	return hash;
}

static void save_directory_for(LPCSTR root, LPCWSTR name, char *directory, unsigned long size)
{
	unsigned long long hash = save_name_hash(name);
	unsigned long length = (unsigned long)strlen(root);
	const char *separator = (length && (root[length - 1] == '\\' || root[length - 1] == '/')) ? "" : "\\";

	snprintf(directory, size, "%s%s" SAVE_DATA_DIRECTORY "\\%012llX\\", root, separator, hash & 0xffffffffffffULL);
}

static BOOL save_read_name(const char *directory, WCHAR *name, unsigned long name_count)
{
	char meta_path[MAX_PATH + 32];
	HANDLE file;
	DWORD read = 0;
	BOOL success;

	snprintf(meta_path, sizeof(meta_path), "%s" SAVE_META_FILE, directory);
	file = CreateFileA(meta_path, GENERIC_READ, 0, NULL, OPEN_EXISTING, 0, NULL);
	if (file == INVALID_HANDLE_VALUE)
		return FALSE;
	memset(name, 0, name_count * sizeof(WCHAR));
	success = ReadFile(file, name, (name_count - 1) * sizeof(WCHAR), &read, NULL);
	CloseHandle(file);
	return success;
}

static BOOL delete_tree(const char *xbox_directory);

/* the file's every byte read, and zero */
static BOOL save_file_is_blank(const char *path)
{
	unsigned char bytes[16 * 1024];
	HANDLE file = CreateFileA(path, GENERIC_READ, 0, NULL, OPEN_EXISTING, 0, NULL);
	DWORD read = 0, index;
	BOOL blank;

	if (file == INVALID_HANDLE_VALUE)
		return FALSE;
	while ((blank = ReadFile(file, bytes, sizeof(bytes), &read, NULL)) && read)
	{
		for (index = 0; index < read && !bytes[index]; index++)
			;
		if (index < read)
		{
			blank = FALSE;
			break;
		}
	}
	CloseHandle(file);
	return blank;
}

static BOOL save_files_are_same(const char *path, const char *other_path)
{
	unsigned char bytes[8 * 1024], other_bytes[8 * 1024];
	HANDLE file = CreateFileA(path, GENERIC_READ, 0, NULL, OPEN_EXISTING, 0, NULL);
	HANDLE other = CreateFileA(other_path, GENERIC_READ, 0, NULL, OPEN_EXISTING, 0, NULL);
	DWORD read = 0, other_read = 0;
	BOOL same = file != INVALID_HANDLE_VALUE && other != INVALID_HANDLE_VALUE;

	while (same)
	{
		same = ReadFile(file, bytes, sizeof(bytes), &read, NULL) &&
			ReadFile(other, other_bytes, sizeof(other_bytes), &other_read, NULL) &&
			read == other_read && !memcmp(bytes, other_bytes, read);
		if (!read)
			break;
	}
	if (file != INVALID_HANDLE_VALUE)
		CloseHandle(file);
	if (other != INVALID_HANDLE_VALUE)
		CloseHandle(other);
	return same;
}

/* every file of the player's in the folder is in `other` too; with no `other` there is none */
static BOOL save_folder_is_spare(const char *directory, const char *other)
{
	char path[MAX_PATH * 2], other_path[MAX_PATH * 2];
	WIN32_FIND_DATAA data;
	HANDLE find;
	BOOL spare = TRUE;

	if (snprintf(path, sizeof(path), "%s*", directory) >= (int)sizeof(path))
		return FALSE;
	find = FindFirstFileA(path, &data);
	/* (opened, with no file at all in it) */
	if (find == INVALID_HANDLE_VALUE)
		return GetLastError() == ERROR_FILE_NOT_FOUND;
	do
	{
		if (data.cFileName[0] == '.' || !_stricmp(data.cFileName, SAVE_META_FILE))
			continue;
		spare = snprintf(path, sizeof(path), "%s%s", directory, data.cFileName) < (int)sizeof(path) &&
			((!_stricmp(data.cFileName, "savegame.bin") && save_file_is_blank(path)) ||
			(other && snprintf(other_path, sizeof(other_path), "%s%s", other, data.cFileName) < (int)sizeof(other_path) &&
			save_files_are_same(path, other_path)));
	} while (spare && FindNextFileA(find, &data));
	CloseHandle(find);
	return spare;
}

int halo_save_folder_holds_nothing(const char *directory)
{
	return save_folder_is_spare(directory, NULL);
}

int halo_save_folder_is_copied(const char *directory, const char *other)
{
	return save_folder_is_spare(directory, other);
}

/* The name is whole on the disk before anything is put beside it: a power cut that left it empty left a profile no
listing shows, with its name taken. */
static BOOL save_write_name(const char *directory, LPCWSTR name)
{
	extern unsigned char saved_game_persist_replace_file(const char *path, const void *data, long size);
	char meta_path[MAX_PATH + 32];

	snprintf(meta_path, sizeof(meta_path), "%s" SAVE_META_FILE, directory);
	return saved_game_persist_replace_file(meta_path, name, (long)(wcslen(name) * sizeof(WCHAR)));
}

DWORD WINAPI XCreateSaveGame(LPCSTR root_path_name, LPCWSTR save_game_name, DWORD creation_disposition,
	DWORD create_flags, LPSTR path_buffer, UINT buffer_size)
{
	char directory[MAX_PATH];
	char data_directory[MAX_PATH];
	unsigned long root_length = (unsigned long)strlen(root_path_name);
	DWORD attributes;

	(void)create_flags;
	save_directory_for(root_path_name, save_game_name, directory, sizeof(directory));
	attributes = GetFileAttributesA(directory);
	if (attributes != (DWORD)-1)
	{
		if (creation_disposition == CREATE_NEW)
		{
			/* a folder that holds nothing (its name may be missing too, so that no listing shows it) does not keep
			the player from the name */
			if (!halo_save_folder_holds_nothing(directory))
				return ERROR_ALREADY_EXISTS;
			if (!save_write_name(directory, save_game_name))
				return ERROR_DISK_FULL;
		}
	}
	else
	{
		if (creation_disposition == OPEN_EXISTING)
			return ERROR_PATH_NOT_FOUND;
		snprintf(data_directory, sizeof(data_directory), "%s%s" SAVE_DATA_DIRECTORY, root_path_name,
			(root_length && (root_path_name[root_length - 1] == '\\' || root_path_name[root_length - 1] == '/')) ? "" : "\\");
		CreateDirectoryA(root_path_name, NULL);
		CreateDirectoryA(data_directory, NULL);
		if (!CreateDirectoryA(directory, NULL))
			return GetLastError();
		/* (a folder without its name is never listed: not left behind) */
		if (!save_write_name(directory, save_game_name))
		{
			delete_tree(directory);
			return ERROR_DISK_FULL;
		}
	}
	if (path_buffer && buffer_size)
	{
		if (strlen(directory) + 1 > buffer_size)
			return ERROR_INSUFFICIENT_BUFFER;
		strcpy(path_buffer, directory);
	}
	return ERROR_SUCCESS;
}

/* when a file of a saved game's folder goes: the profile's or the game type's own after the rest, and the folder's
name last. An app that ends in between leaves a profile that is still listed, to delete again, or a folder that holds
nothing (halo_save_folder_holds_nothing), and not one that is in no list and holds a saved game. */
enum { SAVE_DELETE_PASSES = 3 };

static int save_delete_pass(const char *name)
{
	if (!_stricmp(name, SAVE_META_FILE))
		return 2;
	return !_stricmp(name, "blam.sav") || !_stricmp(name, "blam.lst");
}

/* (a file that stays ends it before the next pass: a saved game is never left in a folder with no profile) */
static BOOL delete_tree(const char *xbox_directory)
{
	char pattern[MAX_PATH + 4];
	WIN32_FIND_DATAA data;
	HANDLE find;
	BOOL deleted = TRUE;
	int pass;

	snprintf(pattern, sizeof(pattern), "%s*", xbox_directory);
	for (pass = 0; deleted && pass < SAVE_DELETE_PASSES; pass++)
	{
		find = FindFirstFileA(pattern, &data);
		if (find == INVALID_HANDLE_VALUE)
			break;
		do
		{
			char child[MAX_PATH * 2];
			int directory = (data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;

			if (save_delete_pass(data.cFileName) != pass)
				continue;
			/* (a path that does not fit is left) */
			if (snprintf(child, sizeof(child), "%s%s%s", xbox_directory, data.cFileName, directory ? "\\" : "") >=
				(int)sizeof(child) ||
				!(directory ? delete_tree(child) : DeleteFileA(child)))
			{
				deleted = FALSE;
			}
		} while (FindNextFileA(find, &data));
		CloseHandle(find);
	}
	return RemoveDirectoryA(xbox_directory) && deleted;
}

DWORD WINAPI XDeleteSaveGame(LPCSTR root_path_name, LPCWSTR save_game_name)
{
	char directory[MAX_PATH];

	save_directory_for(root_path_name, save_game_name, directory, sizeof(directory));
	if (GetFileAttributesA(directory) == (DWORD)-1)
		return ERROR_PATH_NOT_FOUND;
#ifdef HALO_IOS
	/* A checkpoint may still be on its way into this profile's saved game, on the host's writer thread
	(port/linux/game/saved_game_persist.h). It is withdrawn before the folder is listed, or the file would
	land after the listing and keep the folder. A profile is also deleted from the profile write thread while the
	game plays, so a checkpoint can be posted between the withdrawal and the listing: the folder still being there
	afterwards gets one more withdrawal and listing. */
	{
		extern void host_save_withdraw_folder(const char *folder_path);
		extern void host_save_folder_removing(const char *folder_path);
		extern void host_save_folder_removed(void);
		char host_directory[1024];
		int attempt;

		platform_translate_path(directory, host_directory, sizeof(host_directory));
		/* before the first file goes: an app that ends part of the way does not find the folder put back by the
		Apple TV's copy of these files */
		host_save_folder_removing(host_directory);
		for (attempt = 0; attempt < 2; attempt++)
		{
			host_save_withdraw_folder(host_directory);
			delete_tree(directory);
			if (GetFileAttributesA(directory) == (DWORD)-1)
				break;
		}
		/* A delete, and a rename's last step: the Apple TV's copy of these files forgets the old folder now,
		not a minute from now. */
		host_save_folder_removed();
	}
#else
	delete_tree(directory);
#endif
	return GetFileAttributesA(directory) == (DWORD)-1 ? ERROR_SUCCESS : ERROR_ACCESS_DENIED;
}

struct save_game_find
{
	HANDLE directory_find;
	char data_directory[MAX_PATH];
};

static void save_game_find_destroy(struct platform_handle *handle)
{
	struct save_game_find *find = handle->data;

	if (find->directory_find != INVALID_HANDLE_VALUE)
		CloseHandle(find->directory_find);
	free(find);
}

static BOOL save_game_find_fill(struct save_game_find *find, WIN32_FIND_DATAA *entry, PXGAME_FIND_DATA data)
{
	do
	{
		if (!(entry->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY))
			continue;
		memset(data, 0, sizeof(*data));
		data->wfd = *entry;
		snprintf(data->szSaveGameDirectory, sizeof(data->szSaveGameDirectory), "%s%s\\",
			find->data_directory, entry->cFileName);
		if (save_read_name(data->szSaveGameDirectory, data->szSaveGameName, MAX_GAMENAME))
			return TRUE;
	} while (FindNextFileA(find->directory_find, entry));
	SetLastError(ERROR_NO_MORE_FILES);
	return FALSE;
}

HANDLE WINAPI XFindFirstSaveGame(LPCSTR root_path_name, PXGAME_FIND_DATA find_game_data)
{
	struct save_game_find *find = calloc(1, sizeof(*find));
	struct platform_handle *handle;
	unsigned long root_length = (unsigned long)strlen(root_path_name);
	char pattern[MAX_PATH + 4];
	WIN32_FIND_DATAA entry;

	if (!find)
	{
		SetLastError(ERROR_NOT_ENOUGH_MEMORY);
		return INVALID_HANDLE_VALUE;
	}
	snprintf(find->data_directory, sizeof(find->data_directory), "%s%s" SAVE_DATA_DIRECTORY "\\", root_path_name,
		(root_length && (root_path_name[root_length - 1] == '\\' || root_path_name[root_length - 1] == '/')) ? "" : "\\");
	snprintf(pattern, sizeof(pattern), "%s*", find->data_directory);
	find->directory_find = FindFirstFileA(pattern, &entry);
	if (find->directory_find == INVALID_HANDLE_VALUE || !save_game_find_fill(find, &entry, find_game_data))
	{
		if (find->directory_find != INVALID_HANDLE_VALUE)
			CloseHandle(find->directory_find);
		free(find);
		SetLastError(ERROR_NO_MORE_FILES);
		return INVALID_HANDLE_VALUE;
	}
	handle = platform_handle_new(_platform_handle_find, find, save_game_find_destroy);
	if (!handle)
	{
		CloseHandle(find->directory_find);
		free(find);
		SetLastError(ERROR_NOT_ENOUGH_MEMORY);
		return INVALID_HANDLE_VALUE;
	}
	/* distinguish from plain FindFirstFile handles */
	handle->type = _platform_handle_other;
	return handle;
}

BOOL WINAPI XFindNextSaveGame(HANDLE find_game, PXGAME_FIND_DATA find_game_data)
{
	struct platform_handle *handle = platform_handle_get(find_game, _platform_handle_other);
	struct save_game_find *find;
	WIN32_FIND_DATAA entry;

	if (!handle)
		return FALSE;
	find = handle->data;
	if (!FindNextFileA(find->directory_find, &entry))
		return FALSE;
	return save_game_find_fill(find, &entry, find_game_data);
}

BOOL WINAPI XFindClose(HANDLE find)
{
	return CloseHandle(find);
}

/* ---------- nicknames (recently used names, per title) */

static WCHAR last_nickname[MAX_NICKNAME];

BOOL WINAPI XSetNicknameW(LPCWSTR nickname, BOOL preserve_case)
{
	(void)preserve_case;
	wcsncpy(last_nickname, nickname, MAX_NICKNAME - 1);
	last_nickname[MAX_NICKNAME - 1] = 0;
	return TRUE;
}

HANDLE WINAPI XFindFirstNicknameW(BOOL this_title_only, LPWSTR nickname, UINT size)
{
	(void)this_title_only;
	if (!last_nickname[0] || !size)
	{
		SetLastError(ERROR_NO_MORE_FILES);
		return INVALID_HANDLE_VALUE;
	}
	wcsncpy(nickname, last_nickname, size - 1);
	nickname[size - 1] = 0;
	return platform_handle_new(_platform_handle_other, NULL, NULL);
}

/* ---------- content signatures (SHA-1, keyed with a fixed title key) */

struct sha1_context
{
	unsigned long state[5];
	unsigned long long length;
	unsigned char buffer[64];
	unsigned long buffered;
};

#define SHA1_ROTATE(value, bits) (((value) << (bits)) | ((value) >> (32 - (bits))))

static void sha1_block(struct sha1_context *context, const unsigned char *block)
{
	unsigned long words[80];
	unsigned long a, b, c, d, e;
	int index;

	for (index = 0; index < 16; index++)
	{
		words[index] = ((unsigned long)block[index * 4] << 24) | ((unsigned long)block[index * 4 + 1] << 16) |
			((unsigned long)block[index * 4 + 2] << 8) | block[index * 4 + 3];
	}
	for (; index < 80; index++)
		words[index] = SHA1_ROTATE(words[index - 3] ^ words[index - 8] ^ words[index - 14] ^ words[index - 16], 1);

	a = context->state[0];
	b = context->state[1];
	c = context->state[2];
	d = context->state[3];
	e = context->state[4];
	for (index = 0; index < 80; index++)
	{
		unsigned long f, k, temporary;

		if (index < 20) { f = (b & c) | (~b & d); k = 0x5a827999; }
		else if (index < 40) { f = b ^ c ^ d; k = 0x6ed9eba1; }
		else if (index < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8f1bbcdc; }
		else { f = b ^ c ^ d; k = 0xca62c1d6; }
		temporary = SHA1_ROTATE(a, 5) + f + e + k + words[index];
		e = d;
		d = c;
		c = SHA1_ROTATE(b, 30);
		b = a;
		a = temporary;
	}
	context->state[0] += a;
	context->state[1] += b;
	context->state[2] += c;
	context->state[3] += d;
	context->state[4] += e;
}

static void sha1_initialize(struct sha1_context *context)
{
	memset(context, 0, sizeof(*context));
	context->state[0] = 0x67452301;
	context->state[1] = 0xefcdab89;
	context->state[2] = 0x98badcfe;
	context->state[3] = 0x10325476;
	context->state[4] = 0xc3d2e1f0;
}

static void sha1_update(struct sha1_context *context, const unsigned char *data, unsigned long size)
{
	context->length += size;
	while (size)
	{
		unsigned long count = 64 - context->buffered;

		if (count > size)
			count = size;
		memcpy(context->buffer + context->buffered, data, count);
		context->buffered += count;
		data += count;
		size -= count;
		if (context->buffered == 64)
		{
			sha1_block(context, context->buffer);
			context->buffered = 0;
		}
	}
}

static void sha1_finish(struct sha1_context *context, unsigned char digest[20])
{
	unsigned long long bits = context->length * 8;
	unsigned char padding = 0x80;
	unsigned char length_bytes[8];
	int index;

	sha1_update(context, &padding, 1);
	padding = 0;
	while (context->buffered != 56)
		sha1_update(context, &padding, 1);
	for (index = 0; index < 8; index++)
		length_bytes[index] = (unsigned char)(bits >> (56 - index * 8));
	sha1_update(context, length_bytes, 8);
	for (index = 0; index < 20; index++)
		digest[index] = (unsigned char)(context->state[index / 4] >> (24 - (index % 4) * 8));
}

static const unsigned char signature_title_key[] = "halo-linux content signature";

static void signature_destroy(struct platform_handle *handle)
{
	free(handle->data);
}

HANDLE WINAPI XCalculateSignatureBegin(DWORD flags)
{
	struct sha1_context *context = malloc(sizeof(*context));
	struct platform_handle *handle;

	(void)flags;
	if (!context)
	{
		SetLastError(ERROR_NOT_ENOUGH_MEMORY);
		return INVALID_HANDLE_VALUE;
	}
	sha1_initialize(context);
	sha1_update(context, signature_title_key, sizeof(signature_title_key));
	handle = platform_handle_new(_platform_handle_signature, context, signature_destroy);
	if (!handle)
	{
		free(context);
		SetLastError(ERROR_NOT_ENOUGH_MEMORY);
		return INVALID_HANDLE_VALUE;
	}
	return handle;
}

DWORD WINAPI XCalculateSignatureUpdate(HANDLE calculation, const BYTE *data, ULONG size)
{
	struct platform_handle *handle = platform_handle_get(calculation, _platform_handle_signature);

	if (!handle)
		return ERROR_INVALID_HANDLE;
	sha1_update(handle->data, data, size);
	return ERROR_SUCCESS;
}

DWORD WINAPI XCalculateSignatureEnd(HANDLE calculation, PXCALCSIG_SIGNATURE signature)
{
	struct platform_handle *handle = platform_handle_get(calculation, _platform_handle_signature);

	if (!handle)
		return ERROR_INVALID_HANDLE;
	if (signature)
		sha1_finish(handle->data, signature->Signature);
	CloseHandle(calculation);
	return ERROR_SUCCESS;
}

/* devices: xinput_sdl.c */

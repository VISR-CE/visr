/* The operations and the judge of save_model.h's model run; included after the production functions. */

enum { SAVED_GAME_SIZE = 400, OTHER_SIZE = 464 };

/* what an operation may give up, beyond the model's rules */
enum
{
	OPERATION_REMOVES = 1,      /* a delete: a part of it may be gone, and trying again is the player's */
	OPERATION_MOVES_ASIDE = 2,  /* one saved game is kept aside per slot: the one kept before goes, and an app that
	                               ends in between leaves the slot empty with its saved game aside */
	OPERATION_LAUNCH = 4,       /* no change of the player's: a launch after the system purged the data folder */
};

struct operation { const char *name, *subject, *becomes; int flags; int (*run)(void); };

static long entry_named(const wchar_t *name)
{
	long index;

	for (index = 0; index < entry_count; index++)
		if (!wcscmp(entries[index].display_name, name))
			return index;
	return NONE;
}

/* 1 when the operation says it is done. A profile's or a game type's write answers nobody: it is done unless the
   player is told it is not (saved_game_persist_note_failure) */
static int save_profile_as(const wchar_t *name)
{
	struct player_profile profile = { 0 };
	struct player_input_profile input;
	long index = entry_named(L"old");

	if (index == NONE)
		return 0;
	ustrncpy(profile.player_name, name, MAXIMUM_PLAYER_PROFILE_NAME_LENGTH - 1);
	profile.primary_color_index = 5;
	memset(&input, 'n', sizeof(input));
	player_profile_write(build_saved_game_file_index(_saved_game_file_type_player_profile, 0, index, FALSE, TRUE), &profile, &input);
	return !save_failed;
}
static int save_game_type_as(const wchar_t *name)
{
	struct game_variant variant;
	long index = entry_named(L"oldtype");

	if (index == NONE)
		return 0;
	memset(&variant, 0, sizeof(variant));
	ustrncpy(variant.human_readable_game_description, name, MAXIMUM_GAME_VARIANT_NAME_LENGTH - 1);
	memset(variant.rules, 'n', sizeof(variant.rules));
	playlist_profile_write(build_saved_game_file_index(_saved_game_file_type_game_variant, 0, index, FALSE, TRUE), &variant);
	return !save_failed;
}
static int run_profile(void) { return save_profile_as(L"old"); }
static int run_game_type(void) { return save_game_type_as(L"oldtype"); }
static int run_rename_profile(void) { return save_profile_as(L"renamed"); }
static int run_rename_game_type(void) { return save_game_type_as(L"renamedtype"); }
/* a name in use: the profile keeps its folder, with the new name in its file, and both profiles stay */
static int run_rename_onto_another(void) { return save_profile_as(L"bystander"); }
static int run_new_profile(void) { return player_profile_new(0, L"another") != NONE || !save_failed; }
static int run_new_game_type(void) { return playlist_profile_new(0, L"another") != NONE || !save_failed; }
static int run_delete_profile(void) { return XDeleteSaveGame("u:\\", L"old") == 0; }
static int run_delete_game_type(void) { return XDeleteSaveGame("u:\\", L"oldtype") == 0; }

static void saved_game_paths(char *session_path, char *target_path)
{
	char path[300];

	game_state_get_persistent_storage_path(path);
	strcat(path, "savegame.bin");
	host_path_of(path, target_path, 1024);
	host_path_of("z:\\savegame.bin", session_path, 1024);
}

static int save_game(size_t size)
{
	byte image[OTHER_SIZE];
	char session_path[1024], target_path[1024];

	memset(image, 'c', sizeof(image));
	saved_game_paths(session_path, target_path);
#ifdef SAVE_ATOMIC_HOST_WRITER
	return save_writer_write_now(session_path, target_path, image, size);
#else
	return persist_replace_host_file(target_path, image, (long)size);
#endif
}
static int run_save_game(void) { return save_game(SAVED_GAME_SIZE); }
/* a saved game this build cannot load is set aside, then the first checkpoint takes its place */
static int run_set_aside(void)
{
	int saved;

	game_state_set_persistent_storage_aside(FALSE);
	saved = save_game(SAVED_GAME_SIZE);
	return saved && !save_failed;
}

#ifdef SAVE_ATOMIC_HOST_WRITER
static int run_save_other_size(void) { return save_game(OTHER_SIZE); }

/* the worker's way: a checkpoint read a piece at a time */
static int checkpoint_piece(void *context, uint8_t *piece, size_t count, size_t offset)
{
	(void)context; (void)offset;
	memset(piece, 'p', count);
	return SAVE_WRITER_PIECE_READ;
}
static int run_checkpoint(void)
{
	char session_path[1024], target_path[1024], temporary_path[1024];

	saved_game_paths(session_path, target_path);
	return save_writer_temporary_path(session_path, target_path, temporary_path, sizeof(temporary_path)) &&
		save_writer_replace_with_pieces(&fault_io, checkpoint_piece, NULL, temporary_path, target_path, SAVED_GAME_SIZE,
			NULL, NULL) == SAVE_WRITER_REPLACED;
}
/* config.toml, as the iOS guest saves it (config_save_atomic, port_config_text.h) */
static int run_settings(void)
{
	char path[600];

	snprintf(path, sizeof(path), "%s/config.toml", case_folder);
	return host_save_replace_file(path, path, "[audio]\nvolume = 0.5\n", 21);
}
#endif

#ifdef SAVE_ATOMIC_HOST_WRITER
/* A rename whose old folder could not be deleted left both, and a checkpoint for the folder named is still with the
   writer when the saved games are listed. Prints whether that checkpoint is then the folder's saved game, and how many
   profiles are listed once it is written. */
static int queued_checkpoint(const char *folder, const char *into)
{
	static byte image[SAVED_GAME_SIZE], saved[SAVED_GAME_SIZE];
	char session_path[1024], old_path[1024], new_path[1024], path[300];
	const char *target_path;
	FILE *file;
	int kept, with_both;

	snprintf(case_folder, sizeof(case_folder), "%s", folder);
	assert((size_t)snprintf(root, sizeof(root), "%s/save", folder) < sizeof(root));
	assert(mkdir(case_folder, 0755) == 0 && mkdir(root, 0755) == 0);
	make_folders("z:\\");
	make_folders("u:\\UDATA");
	assert(player_profile_new(0, L"old") != NONE);
	saved_game_paths(session_path, old_path);
	assert(save_game(SAVED_GAME_SIZE));
	enumerate_memory_units();
	/* the rename, but for its last step */
	deletes_refused = 1;
	(void)save_profile_as(L"renamed");
	deletes_refused = 0;
	save_directory_for("u:\\", L"renamed", path, sizeof(path));
	strcat(path, "savegame.bin");
	host_path_of(path, new_path, sizeof(new_path));
	assert(access(old_path, F_OK) == 0 && access(new_path, F_OK) == 0);
	/* (the new folder is the spare one when the old one has more) */
	target_path = !strcmp(into, "new") ? new_path : old_path;
	if (target_path == new_path)
		assert(remove(new_path) == 0);

	fault_io.open = held_io_open;
	save_writer_start(&fault_io, writer_log);
	atomic_store(&worker_held, 1);
	memset(image, 'q', sizeof(image));
	assert(save_writer_checkpoint_store(image, sizeof(image), session_path, target_path));
	enumerate_memory_units();
	with_both = entry_count;
	atomic_store(&worker_held, 0);
	assert(save_writer_wait(TEST_WAIT_CAP_SECONDS));
	file = fopen(target_path, "rb");
	kept = file && fread(saved, 1, sizeof(saved), file) == sizeof(saved) && saved[sizeof(saved) - 1] == 'q';
	if (file)
		fclose(file);
	enumerate_memory_units();
	printf("kept=%d listed=%d then=%ld\n", kept, with_both, (long)entry_count);
	return 0;
}
#endif

static void launch(void);
static int run_launch(void) { launch(); return 1; }

static const struct operation operations[] = {
	{ "profile", "old", NULL, 0, run_profile },
	{ "game-type", "oldtype", NULL, 0, run_game_type },
	{ "rename-profile", "old", "renamed", 0, run_rename_profile },
	{ "rename-game-type", "oldtype", "renamedtype", 0, run_rename_game_type },
	{ "rename-onto-another", "old", NULL, 0, run_rename_onto_another },
	{ "new-profile", "another", NULL, 0, run_new_profile },
	{ "new-game-type", "another", NULL, 0, run_new_game_type },
	{ "delete-profile", "old", NULL, OPERATION_REMOVES, run_delete_profile },
	{ "delete-game-type", "oldtype", NULL, OPERATION_REMOVES, run_delete_game_type },
	{ "save-game", "old", NULL, 0, run_save_game },
	{ "set-aside", "old", NULL, OPERATION_MOVES_ASIDE, run_set_aside },
#ifdef SAVE_ATOMIC_HOST_WRITER
	{ "save-other-size", "old", NULL, OPERATION_MOVES_ASIDE, run_save_other_size },
	{ "checkpoint", "old", NULL, 0, run_checkpoint },
	{ "settings", "settings", NULL, 0, run_settings },
	{ "purge-launch", NULL, NULL, OPERATION_LAUNCH, run_launch },
#endif
};

/* what the player has to begin with (an iCloud download or an Apple TV restore brings a profile with no saved game) */
enum { START_FULL, START_NO_SAVED_GAME, STARTS };
static const char *const start_names[STARTS] = { "full", "no-saved-game" };

/* ---- what the player sees */

static int compare_lines(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

static void add_line(char *lines, const char *who, const char *file, const char *path)
{
	unsigned long crc;
	byte data[2048];
	size_t size, index, length = strlen(lines);
	FILE *opened = fopen(path, "rb");

	assert(opened);
	size = fread(data, 1, sizeof(data), opened);
	fclose(opened);
	for (index = 0; index < size && !data[index]; index++)
		;
	/* (a saved game of zeros is none) */
	if (index == size && !strcmp(file, "savegame.bin"))
		return;
	crc_new(&crc);
	crc_checksum_buffer(&crc, data, (long)size);
	assert(length + 400 < MODEL_TEXT);
	snprintf(lines + length, MODEL_TEXT - length, "%s|%s|%zu-%lx\n", who, file, size, crc);
}

static void add_folder(char *lines, const char *who, const char *path)
{
	DIR *folder = opendir(path);
	struct dirent *entry;
	char file[1400];

	while (folder && (entry = readdir(folder)) != NULL)
		if (entry->d_name[0] != '.' && strcmp(entry->d_name, SAVE_META_FILE))
		{
			snprintf(file, sizeof(file), "%s/%s", path, entry->d_name);
			add_line(lines, who, entry->d_name, file);
		}
	if (folder)
		closedir(folder);
}

/* the listing's entries with their files, the settings, and whatever is in a folder no list shows */
static void take_lines(void)
{
	char unsorted[MODEL_TEXT] = "", path[1400], name[300], *lines[128], *line;
	int count = 0, index;
	struct dirent *entry;
	DIR *folder;

	for (index = 0; index < entry_count; index++)
	{
		wide_to_ascii(entries[index].display_name, name, sizeof(name));
		if (!entries[index].valid)
			strcat(name, "(damaged)");
		host_path_of(entries[index].path, path, sizeof(path));
		*strrchr(path, '/') = 0;
		add_folder(unsorted, name, path);
	}
	host_path_of("u:\\UDATA", path, sizeof(path));
	folder = opendir(path);
	while (folder && (entry = readdir(folder)) != NULL)
	{
		snprintf(name, sizeof(name), "/%s/", entry->d_name);
		for (index = 0; index < entry_count; index++)
		{
			char listed[1400];

			host_path_of(entries[index].path, listed, sizeof(listed));
			if (strstr(listed, name))
				break;
		}
		if (entry->d_name[0] == '.' || index < entry_count)
			continue;
		host_path_of("u:\\UDATA\\", path, sizeof(path));
		snprintf(path + strlen(path), sizeof(path) - strlen(path), "/%s", entry->d_name);
		add_folder(unsorted, "(in no list)", path);
	}
	if (folder)
		closedir(folder);
	snprintf(path, sizeof(path), "%s/config.toml", case_folder);
	if (access(path, F_OK) == 0)
		add_line(unsorted, "settings", "config.toml", path);
	for (line = strtok(unsorted, "\n"); line; line = strtok(NULL, "\n"))
		lines[count++] = line;
	qsort(lines, (size_t)count, sizeof(*lines), compare_lines);
	shared->lines[0] = 0;
	for (index = 0; index < count; index++)
		strcat(strcat(shared->lines, lines[index]), "\n");
}

static size_t line_length(const char *line) { return (size_t)(strchr(line, '\n') - line); }

static int has_line(const char *lines, const char *line, size_t length)
{
	for (; *lines; lines = strchr(lines, '\n') + 1)
		if (!strncmp(lines, line, length) && lines[length] == '\n')
			return 1;
	return 0;
}

/* every line of `lines` is in `in`, or in `or_in`; `except` begins the lines of a file that is not asked for */
static int all_lines(const char *lines, const char *in, const char *or_in, const char *except)
{
	const char *line = lines;

	for (; *line; line = strchr(line, '\n') + 1)
	{
		if (except && !strncmp(strchr(line, '|'), except, strlen(except)))
			continue;
		if (!has_line(in, line, line_length(line)) && !(or_in && has_line(or_in, line, line_length(line))))
			return 0;
	}
	return 1;
}

static int line_is_of(const char *line, const char *who)
{
	return who && strlen(who) == (size_t)(strchr(line, '|') - line) && !strncmp(line, who, strlen(who));
}

/* a rename that got no further than the record in the old folder: still one profile, under its old name */
static void half_renamed(const struct operation *operation, const char *before, const char *after, char *lines)
{
	const char *line, *record;

	lines[0] = 0;
	for (line = before; *line; line = strchr(line, '\n') + 1)
	{
		char text[400];

		snprintf(text, sizeof(text), "%.*s\n", (int)line_length(line), line);
		if (line_is_of(line, operation->subject) && !strncmp(strchr(line, '|'), "|blam.", 6))
			for (record = after; *record; record = strchr(record, '\n') + 1)
				if (line_is_of(record, operation->becomes) && !strncmp(strchr(record, '|'), "|blam.", 6))
					snprintf(text, sizeof(text), "%s%.*s\n", operation->subject,
						(int)(strchr(record, '\n') - strchr(record, '|')), strchr(record, '|'));
		strcat(lines, text);
	}
}

/* Known and open, on Apple TV: an app that ends after the old folder's file is deleted and before the backup is told
   (host_save_folder_removed) finds that file in the backup at the next launch and puts it back, as it was before the
   rename. Nothing is lost; the old name is there once more, with no saved game. */
static int backup_brought_back(const char *lines, const char *before, const char *after)
{
#ifdef SAVE_ATOMIC_HOST_WRITER
	const char *line;

	for (line = lines; *line; line = strchr(line, '\n') + 1)
		if (!has_line(after, line, line_length(line)) &&
			!(has_line(before, line, line_length(line)) && !strncmp(strchr(line, '|'), "|blam.", 6)))
			return 0;
	return all_lines(after, lines, NULL, NULL);
#else
	(void)lines; (void)before; (void)after;
	return 0;
#endif
}

/* ---- the run */

/* what the host and the game do at a launch, up to the menus: files the system purged come back, what an ended
   write left goes, and the saved games are listed (host_defaults_backup_restore, host_save_writer_start) */
static void launch(void)
{
#ifdef SAVE_ATOMIC_HOST_WRITER
	defaults_backup_summary summary = { 0 };
	int restored = defaults_backup_restore(case_folder, &backup_store, &summary);
	char session[1024];

	backup_enabled = !(restored != 0 && summary.failed > 0);
	host_path_of("z:\\", session, sizeof(session));
	save_writer_clean(&fault_io, session);
#endif
	enumerate_memory_units();
	backup_pass();
}

static int remove_one(const char *path, const struct stat *status, int type, struct FTW *where)
{
	(void)status; (void)type; (void)where;
	return remove(path);
}
static void remove_all(const char *path) { nftw(path, remove_one, 8, FTW_DEPTH | FTW_PHYS); }

/* what happens in a process of its own, so that it can end there: 9 when it did. No `run` is a launch whose lines
   are taken */
static int in_child(int (*run)(void), const char *kind, int at)
{
	int status;
	pid_t child;

	fflush(NULL);
	child = fork();
	assert(child >= 0);
	if (!child)
	{
		int done;

		if (!run)
		{
			launch();
			take_lines();
			_exit(0);
		}
		/* (the launch this operation follows, before anything goes wrong) */
		if (run != run_launch)
			launch();
		steps = 0;
		fault_kind = kind;
		fault_step = at;
		done = run();
		shared->steps = steps;
		shared->told = !done;
		if (steps + 1 == at)
			model_power_cut();
		_exit(0);
	}
	assert(waitpid(child, &status, 0) == child);
	if (!WIFEXITED(status) || (WEXITSTATUS(status) != 0 && WEXITSTATUS(status) != 9))
	{
		fprintf(stderr, "the operation ended by itself at %s:%d\n", kind, at);
		exit(1);
	}
	return WEXITSTATUS(status);
}

static void launch_and_take_lines(void) { assert(in_child(NULL, "none", 0) == 0); }

static void put_saved_game(const char *file, int value, size_t size)
{
	byte data[OTHER_SIZE];
	char path[300];

	memset(data, value, sizeof(data));
	game_state_get_persistent_storage_path(path);
	strcat(path, file);
	put_file(path, data, size);
}

/* the player's files as the earlier runs left them, made by the game's own functions */
static int make_start(void)
{
	char path[600];
	FILE *file;

	assert(player_profile_new(0, L"old") != NONE && playlist_profile_new(0, L"oldtype") != NONE);
	assert(player_profile_new(0, L"bystander") != NONE);
	snprintf(path, sizeof(path), "%s/config.toml", case_folder);
	file = fopen(path, "wb");
	assert(file && fputs("[audio]\nvolume = 1.0\n", file) >= 0 && fclose(file) == 0);
	return 1;
}

static void purge(void)
{
	char path[600];

	remove_all(root);
	snprintf(path, sizeof(path), "%s/config.toml", case_folder);
	remove(path);
}

static void begin_case(const struct operation *operation, int start)
{
	remove_all(case_folder);
	remove(backup_path);
	assert(mkdir(case_folder, 0755) == 0 && mkdir(root, 0755) == 0);
	make_folders("z:\\");
	make_folders("u:\\UDATA");
	assert(in_child(make_start, "none", 0) == 0);
	if (start == START_FULL)
	{
		put_saved_game("savegame.bin", 's', SAVED_GAME_SIZE);
		put_saved_game("savegame.bin" SAVED_GAME_ASIDE_SUFFIX, 'a', OTHER_SIZE);
	}
	else
	{
		char session_path[1024], target_path[1024];

		saved_game_paths(session_path, target_path);
		assert(remove(target_path) == 0);
	}
	if (operation->flags & OPERATION_LAUNCH)
	{
		launch_and_take_lines();
		purge();
	}
}

static const char *judge(const struct operation *operation, int start, const char *kind, int at, const char *before,
	const char *after)
{
	static char lines[MODEL_TEXT], half[MODEL_TEXT];
	int ended, told;

	begin_case(operation, start);
	ended = in_child(operation->run, kind, at);
	told = !ended && shared->told;
	launch_and_take_lines();
	strcpy(lines, shared->lines);
	if (operation->becomes)
	{
		half_renamed(operation, before, after, half);
		if (strcmp(lines, before) && strcmp(lines, after) && strcmp(lines, half) &&
			!(ended && backup_brought_back(lines, before, after)))
			return "leaves neither the one nor the other";
	}
	else if (!all_lines(lines, before, after, NULL))
		return "shows what was never saved";
	else if (operation->flags & OPERATION_REMOVES)
	{
		if (!all_lines(after, lines, NULL, NULL))
			return "takes more than it was asked to";
	}
	else if (!all_lines(before, lines, NULL, NULL) && !all_lines(after, lines, NULL, NULL) &&
		!((operation->flags & OPERATION_MOVES_ASIDE) &&
			(all_lines(after, lines, NULL, "|savegame.bin|") || all_lines(before, lines, NULL, "|savegame.bin.old|") ||
			/* (it could not be moved, and the player is told: the checkpoint takes its place) */
			(told && all_lines(before, lines, NULL, "|savegame.bin|")))))
		return "loses files";
	if (!ended && !told && strcmp(lines, after))
		return "is not done, and nobody is told";
	if (strcmp(lines, after) && (!strcmp(lines, before) || operation->becomes || (operation->flags & OPERATION_REMOVES)))
	{
		assert(in_child(operation->run, "none", 0) == 0);
		launch_and_take_lines();
		if (strcmp(shared->lines, after))
			return "does not work when it is asked for again";
	}
	return NULL;
}

/* what a clean run must leave, from what was there: the model's own idea, not the run's */
static const char *judge_clean(const struct operation *operation, const char *before, const char *after)
{
	const char *line;

	for (line = before; *line; line = strchr(line, '\n') + 1)
	{
		const char *file = strchr(line, '|');
		int is_subject = line_is_of(line, operation->subject);

		if (!is_subject && !has_line(after, line, line_length(line)))
			return "changes a file that is not its own";
		if (operation->becomes && is_subject)
		{
			char expected[400];

			if (has_line(after, line, line_length(line)))
				return "is not done";
			snprintf(expected, sizeof(expected), "%s%.*s", operation->becomes, (int)(strchr(file, '\n') - file), file);
			if (strncmp(file, "|blam.", 6) && !has_line(after, expected, strlen(expected)))
				return "loses a file on the way to the new name";
		}
	}
	if (!(operation->flags & OPERATION_LAUNCH) && !strcmp(before, after))
		return "is not done";
	for (line = after; operation->becomes && *line; line = strchr(line, '\n') + 1)
		if (line_is_of(line, operation->subject))
			return "is not done";
	return NULL;
}

/* (saved games are too large for the backup) */
static void drop_saved_games(char *lines)
{
	char *from = lines, *to = lines, *end;

	for (; *from; from = end)
	{
		end = strchr(from, '\n') + 1;
		if (strncmp(strchr(from, '|'), "|savegame", 9))
		{
			memmove(to, from, (size_t)(end - from));
			to += end - from;
		}
	}
	*to = 0;
}

static int model(const char *folder, const char *only)
{
	static const struct { const char *name; int writes_only, after_the_end; } kinds[] = {
		{ "kill", 0, 0 }, { "tear", 1, 0 }, { "fail", 0, 0 }, { "full", 1, 0 }, { "power", 0, 1 }, { "zeros", 0, 1 } };
	static char before[MODEL_TEXT], after[MODEL_TEXT];
	size_t index, kind;
	int start, at, runs = 0, findings = 0;

	shared = mmap(NULL, sizeof(*shared), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
	assert(shared != MAP_FAILED);
	snprintf(case_folder, sizeof(case_folder), "%s", folder);
	assert((size_t)snprintf(root, sizeof(root), "%s/save", folder) < sizeof(root));
	assert((size_t)snprintf(backup_path, sizeof(backup_path), "%s.defaults", folder) < sizeof(backup_path));
	for (start = 0; start < STARTS; start++)
		for (index = 0; index < sizeof(operations) / sizeof(*operations); index++)
		{
			const struct operation *operation = &operations[index];
			char is_write[MODEL_STEPS];
			const char *wrong;
			int count;

			if (only && strcmp(only, operation->name))
				continue;
			begin_case(operation, start);
			if (!(operation->flags & OPERATION_LAUNCH))
				launch_and_take_lines();
			strcpy(before, shared->lines);
			if (operation->flags & OPERATION_LAUNCH)
				drop_saved_games(before);
			assert(in_child(operation->run, "none", 0) == 0);
			count = shared->steps;
			assert(count > 0 && count < MODEL_STEPS);
			memcpy(is_write, shared->is_write, sizeof(is_write));
			launch_and_take_lines();
			strcpy(after, shared->lines);
			wrong = judge_clean(operation, before, after);
			if (wrong)
			{
				findings++;
				printf("%s %s: %s\n", start_names[start], operation->name, wrong);
			}
			for (kind = 0; kind < sizeof(kinds) / sizeof(*kinds); kind++)
				for (at = 1; at <= count + kinds[kind].after_the_end; at++)
				{
					if (kinds[kind].writes_only && !is_write[at])
						continue;
					runs++;
					wrong = judge(operation, start, kinds[kind].name, at, before, after);
					if (!wrong)
						continue;
					findings++;
					printf("%s %s %s:%d of %d: %s\n", start_names[start], operation->name, kinds[kind].name, at, count, wrong);
					if (only)
						printf("--- before\n%s--- after\n%s--- shown\n%s", before, after, shared->lines);
				}
		}
	printf("runs=%d findings=%d\n", runs, findings);
	return 0;
}

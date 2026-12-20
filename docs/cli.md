[← Back to the README](../README.md)

# Codetta in the terminal: `codetta tag`

Quick tag edits without opening the app: the same tag editing, presets and Organize (with your
pattern or Picard naming script) as Codetta itself, because it's the same code. Every write is the
app's safe write (a copy is checked before it replaces the file), and every change can be undone.

It comes with Codetta: installed with pipx, uv, Homebrew or snap, `codetta tag` is already there. In
Docker: `docker exec -it codetta codetta-admin tag …` (it runs as your `PUID`, so the files it
writes stay yours), with paths inside the container, like `/music/Artist/Album`.

## Commands

Each takes files or folders (a folder means every song inside it, in file-name order).

```sh
codetta tag show Album/                          # the tags (--keys artist,title,genre for a few, --json for scripts)
codetta tag set Album/ -s genre="Rap; Trap" -s date=2024    # ";" separates values, like the editor
codetta tag set *.mp3 -r comment                 # remove a tag
codetta tag set Album/ -s album="Better Name" --dry-run      # what would change, nothing written

codetta tag preset list                          # your presets (the app's, from the same config folder)
codetta tag preset apply Single song.flac        # fill empty tags from a preset (--overwrite to replace them)

codetta tag organize Downloads/Album             # where your Organize pattern would put them; nothing moves
codetta tag organize Downloads/Album --apply     # and move them (with their covers and lyrics)
codetta tag organize Album/ --pattern '%albumartist%/%album%/$num(%tracknumber%,2) %title%'   # a Picard script, as it is

codetta tag undo                                 # put back the last change made with codetta tag (again for the one before)
```

## Shorter to type

Make your own alias (it's yours, so it can't clash with anything Codetta installs):

```sh
alias ct="codetta tag"        # add to ~/.bashrc or ~/.zshrc; then: ct show Album/
```

## Where it looks

- **Presets and your Organize pattern:** Codetta's config folder (`$CODETTA_CONFIG_DIR`, or the app's
  usual one), so they're the ones you made in the app.
- **Your music folder** (for Organize): `--music`, or `$CODETTA_MUSIC_DIR`, or `~/Music`.
- **Undo:** changes made here are kept in `cli-activity.jsonl` in the config folder, apart from the
  app's Activity (which a running app keeps in memory), and `codetta tag undo` takes them back.

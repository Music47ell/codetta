// Wiring: connecting the page's buttons, keys and gestures to what they do.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { setupConsole } from "./console.js";
import { setupTapTime } from "./taptime.js";
import { canFindLyrics, findLyricsFor } from "./findlyrics.js";
import { $, ask, closeDialog, h } from "./dom.js";
import { browserLanguage, chosenLanguage, currentLanguage, LANGUAGES, setLanguage, t as tr } from "./i18n.js";
import { els, isListener, plural, state, toast } from "./state.js";
import { getTheme, setTheme, THEME_LABEL, THEMES } from "./theme.js";
import {
  addTagFilter, folderLinkPath, hashFor, isSearch, loadFolder, navigate, onHistoryChange, openTagFilter,
  prefetchFolder, renderFilterChips, renderSelectionBar, SEARCH, searchQuery, updateRowStates,
} from "./browse.js";
import { bang, BANGS, iconButton, renderBangSuggestions, setBang, syncRoll, takeBang } from "./search.js";
import { cancelLiveSuggestions, hideSuggestPanel, moveSuggestion, pickSuggestion, rememberSearch } from "./suggest.js";
import { downloadSelection, isPhone, openActions, openReplace, openToolsMenu, refreshLibrary, renderFolders, renderTracks } from "./tools.js";
import {
  closeEditor, confirmDiscard, fieldLabel, isDirty, loadClipboard, openEditor, pollLog, renderToolbar, saveEditor,
  saveToFolder, setAdvanced, stopLogPolling, syncLogTile,
} from "./editor.js";
import { activity, renderActivity } from "./activity.js";
import { openFromNames } from "./fromnames.js";
import { openFillTag } from "./filltag.js";
import { openTracklist } from "./tracklist.js";
import { doApply, openApply, openManage, refillApply, runPreview, syncApplyUi } from "./presets.js";
import { runTaggerScripts, setHealthEnabled } from "./library.js";
import { setupSettings } from "./settings.js";
import { openAddTo, setupYours } from "./yours.js";
import { selectedSongItems } from "./playlistsongs.js";
import { compareSelected, copySelected, matchSelected, pasteSelected, setupSelectionTools, syncSelectionTools } from "./selection.js";
import { placeAccount, setPasswordOpen, syncAccountTiles } from "./account.js";
import { setupArtistNames } from "./artists.js";
import { openReport, openTrash, pickImport, quickImportFolder, quickImportName, setupContextMenu, setupDropImport } from "./files.js";
import { applyFestive } from "./festive.js";
import { setupBarTitle } from "./bartitle.js";
import { setupPress } from "./press.js";
import { setupTabGlide } from "./glide.js";
import { setupRowSwipes } from "./swiperows.js";
import { activityKey } from "./activitypage.js";
import { setupMultiSelect } from "./multiselect.js";
import { playAll, queueTracks } from "./player.js";

// ---- Wiring -------------------------------------------------------------------------------------------------------

export function bindEvents() {
  applyFestive(); // the holiday look, if this browser has it on (Settings → Holidays)
  window.addEventListener("popstate", onHistoryChange);
  window.addEventListener("hashchange", onHistoryChange); // hand-typed URLs
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const path = folderLinkPath(e);
    if (path == null) return;
    e.preventDefault();
    navigate(path);
  });
  document.addEventListener("pointerdown", (e) => prefetchFolder(folderLinkPath(e), { force: true }), { passive: true });
  let hoverPrefetchTimer = 0;
  let hoverPrefetchPath = null;
  document.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    const path = folderLinkPath(e);
    if (path == null || path === hoverPrefetchPath) return;
    clearTimeout(hoverPrefetchTimer);
    hoverPrefetchPath = path;
    hoverPrefetchTimer = setTimeout(() => { hoverPrefetchTimer = 0; prefetchFolder(path); }, 150);
  }, { passive: true });
  document.addEventListener("pointerout", (e) => {
    if (e.pointerType !== "mouse" || !hoverPrefetchTimer) return;
    const next = e.relatedTarget ? folderLinkPath({ target: e.relatedTarget }) : null;
    if (next !== hoverPrefetchPath) {
      clearTimeout(hoverPrefetchTimer);
      hoverPrefetchTimer = 0;
      hoverPrefetchPath = null;
    }
  }, { passive: true });
  window.addEventListener("beforeunload", (e) => { if (isDirty()) { e.preventDefault(); e.returnValue = ""; } });

  $("#theme-btn").addEventListener("click", () => {
    const next = THEMES[(THEMES.indexOf(getTheme()) + 1) % THEMES.length];
    setTheme(next);
    toast(THEME_LABEL[next]);
  });

  let filterTimer = null;
  els.filter.addEventListener("input", () => {
    clearTimeout(filterTimer); // redraw once typing pauses, not on every keystroke
    if (bang.kind && /^\s/.test(els.filter.value)) els.filter.value = els.filter.value.trimStart(); // the space after "!mb"
    syncRoll();
    renderBangSuggestions();
    if (takeBang() || bang.kind || els.filter.value.startsWith("!")) return; // a bang search, not a filter
    if (isSearch()) {
      // While searching, the box *is* the search: re-run it as you type.
      filterTimer = setTimeout(() => {
        const q = els.filter.value.trim();
        if (!q || q === searchQuery()) return;
        history.replaceState({ path: SEARCH + q }, "", hashFor(SEARCH + q));
        loadFolder(SEARCH + q);
      }, 350);
      return;
    }
    // An album, an artist and Home stay as they are: what you type looks through the whole library there, and
    // a page emptied behind the results reads as if its songs were gone. Lists narrow down to what you type.
    const y = state.folder?.yours;
    if (y && (!y.view || y.view === "album" || y.view === "artist")) return;
    filterTimer = setTimeout(() => {
      state.filter = els.filter.value.trim();
      renderFolders();
      renderTracks();
      renderFilterChips();
    }, 120);
  });
  els.filter.addEventListener("click", () => { if ($("#bang-suggest").hidden) renderBangSuggestions(); }); // already in it: its menu comes back
  els.filter.addEventListener("keydown", (e) => {
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !e.altKey && !e.metaKey && !e.ctrlKey) {
      if (moveSuggestion(e.key === "ArrowDown" ? 1 : -1)) e.preventDefault();
      return;
    }
    if (e.key === "Enter" && !e.isComposing && pickSuggestion()) { e.preventDefault(); return; }
    if (bang.kind) {
      if (e.key === "Enter") { e.preventDefault(); rememberSearch({ kind: "text", q: els.filter.value.trim(), bang: bang.kind }); BANGS[bang.kind].run(els.filter.value); }
      else if (e.key === "Backspace" && !els.filter.value) { e.preventDefault(); setBang(false); }
      else if (e.key === "Escape") { els.filter.value = ""; setBang(false); }
      return;
    }
    if (e.key !== "Enter") return;
    const q = els.filter.value.trim();
    if (q && !isSearch()) { e.preventDefault(); clearTimeout(filterTimer); rememberSearch({ kind: "text", q }); navigate(SEARCH + q); cancelLiveSuggestions(); hideSuggestPanel(); }
  });
  els.filter.addEventListener("search", () => { // the ✕ in the search box
    if (bang.kind && !els.filter.value) { setBang(false); return; }
    if (isSearch() && !els.filter.value) navigate("");
  });

  $("#editor-close").addEventListener("click", () => closeEditor());
  $("#activity-toggle").addEventListener("click", () => {
    activity.open = !activity.open;
    try { localStorage.setItem("codetta-activity-open", activity.open ? "1" : "0"); } catch { /* ignore */ }
    renderActivity();
  });
  $("#activity-all").addEventListener("click", async () => { // the page needs the editor's place on a phone
    if (!(await confirmDiscard())) return;
    closeEditor(true);
    navigate(activityKey());
  });
  $("#cc-activity").addEventListener("click", () => { closeDialog($("#account-dialog")); navigate(activityKey()); });
  els.editorSave.addEventListener("click", () => saveEditor());
  els.editorSaveFolder.addEventListener("click", saveToFolder);
  $("#tagfilter-btn").addEventListener("click", openTagFilter);
  $("#filter-add").addEventListener("click", addTagFilter);
  $("#filter-search").addEventListener("click", () => {
    const key = $("#filter-key").value, value = $("#filter-value").value;
    if (!key || !value) { toast("Pick a value to search for"); return; }
    closeDialog(els.filterDialog);
    navigate(`${SEARCH}${fieldLabel(key)}: ${value}`);
  });
  els.editorForm.addEventListener("submit", (e) => { e.preventDefault(); saveEditor(); });
  // Keep "Copy tags" / "Paste" in sync when tags are copied in another tab.
  window.addEventListener("storage", (e) => {
    if (e.key === "codetta-clipboard") { state.clipboard = loadClipboard(); if (state.editor) renderToolbar(); syncSelectionTools(); }
  });

  setupContextMenu();
  setupArtistNames();
  setupBarTitle(); // a phone: the page's title goes small into the bar as you scroll
  setupPress(); // rows and cards give a little under a finger
  setupTabGlide();
  setupRowSwipes(); // Home's songs: right plays it next, left adds it to the queue
  setupDropImport();
  watchLayoutState();
  // Rows in Settings that open their own window (on top of Settings).
  $("#report-toggle").addEventListener("click", openReport);
  $("#trash-toggle").addEventListener("click", openTrash);
  $("#set-presets").addEventListener("click", openManage);
  $("#log-tile").addEventListener("toggle", () => { if ($("#log-tile").open) pollLog(); else stopLogPolling(); });
  setupSettings();
  syncLogTile();
  $("#sel-clear").addEventListener("click", () => { state.selected.clear(); updateRowStates(); renderSelectionBar(); });
  // In the order they're listed, not the order they were ticked.
  const chosen = () => (state.folder?.tracks || []).filter((t) => state.selected.has(t.path) && !t.error);
  $("#sel-play").addEventListener("click", () => playAll(chosen()));
  $("#sel-next").addEventListener("click", () => queueTracks(chosen(), true));
  $("#sel-queue").addEventListener("click", () => queueTracks(chosen()));
  setupMultiSelect();
  $("#sel-edit").addEventListener("click", () => openEditor([...state.selected]));
  $("#sel-preset").addEventListener("click", () => openApply("selection"));
  $("#sel-actions").addEventListener("click", () => openActions({ paths: [...state.selected] }, `${plural(state.selected.size, "selected song")}`));
  $("#sel-download").addEventListener("click", () => downloadSelection([...state.selected]));
  $("#sel-replace").addEventListener("click", () => openReplace({ paths: [...state.selected] }, `${plural(state.selected.size, "selected song")}`));
  // Phones: the bar can't fit five buttons, so Preset, Replace and Actions share a "…" menu.
  setupSelectionTools();
  setupYours();
  const selMore = iconButton("more", "More", () => openToolsMenu(selMore, [
    ...isPhone() ? [
      { icon: "play", label: "Play", run: () => $("#sel-play").click() },
      { icon: "next", label: "Play next", run: () => $("#sel-next").click() },
      { icon: "queue", label: "Add to queue", run: () => $("#sel-queue").click() },
      { icon: "heart", label: "Add to…", run: () => openAddTo(selMore) },
      ...selectedSongItems()] : [],
    ...isListener() ? [] : [
    { icon: "copy", label: "Copy tags", run: copySelected },
    state.clipboard ? { icon: "paste", label: `Paste ${plural(Object.keys(state.clipboard.tags).length, "tag")}`, run: pasteSelected } : null,
    { icon: "disc", label: "Match album tags", run: matchSelected },
    state.selected.size >= 2 && state.selected.size <= 4 ? { icon: "compare", label: "Compare tags", run: compareSelected } : null,
    { icon: "preset", label: "Use preset", run: () => $("#sel-preset").click() },
    { icon: "replace", label: "Find & replace", run: () => $("#sel-replace").click() },
    { icon: "wand", label: "Actions", run: () => $("#sel-actions").click() },
    { icon: "tag", label: "Tags from file names", run: () => openFromNames({ paths: [...state.selected] }, plural(state.selected.size, "selected song")) },
    { icon: "tag", label: "Fill a tag", run: () => openFillTag({ paths: [...state.selected] }, plural(state.selected.size, "selected song")) },
    canFindLyrics() ? { icon: "lyrics", label: "Find lyrics", run: () => findLyricsFor({ paths: [...state.selected] }) } : null,
    { icon: "code", label: "Run tagger scripts", run: () => runTaggerScripts({ paths: [...state.selected] }, plural(state.selected.size, "selected song")) },
    { icon: "paste", label: "Paste a tracklist", run: () => openTracklist({ paths: [...state.selected] }, plural(state.selected.size, "selected song")) },
    { icon: "download", label: state.selected.size > 1 ? `Download ${state.selected.size} as .zip` : "Download", run: () => $("#sel-download").click() }],
  ].filter(Boolean)), { cls: "sel-more" });
  selMore.id = "sel-more";
  $("#sel-edit").before(selMore);
  // Presets have one door: Use preset, with Manage presets inside it (and Settings → Tag presets).
  $("#apply-manage").addEventListener("click", openManage);
  els.manageDialog.addEventListener("close", refillApply);
  $("#cc-theme").addEventListener("click", () => { $("#theme-btn").click(); syncAccountTiles(); });
  $("#cc-refresh").addEventListener("click", (e) => refreshLibrary(e.currentTarget));
  // Import from the account sheet: into the open Library folder as it is, or matched like new music.
  $("#cc-import").addEventListener("click", async () => {
    closeDialog($("#account-dialog"));
    const here = quickImportFolder(); // the open folder, or the top of the library
    const quick = await ask({ title: "Import music", message: tr("Into “{folder}” as it is, or to your inbox to be matched and placed?", { folder: quickImportName(here) }),
      confirmLabel: "Quick import", cancelLabel: "Import and match" });
    if (quick === null) return; // tapped outside: neither
    pickImport({ quick });
  });
  $("#pw-toggle").addEventListener("click", () => setPasswordOpen($("#password-form").hidden));
  window.addEventListener("resize", () => { if ($("#account-dialog").open) placeAccount(); });
  const healthToggle = $("#health-toggle");
  healthToggle.addEventListener("change", async () => {
    healthToggle.disabled = true;
    try {
      await setHealthEnabled(healthToggle.checked);
      toast(healthToggle.checked ? "Library health on" : "Library health off");
    } catch (err) { healthToggle.checked = !healthToggle.checked; toast(err.message, "error"); }
    finally { healthToggle.disabled = false; }
  });
  // Language: follows the browser unless one is picked (per browser, so a household can differ).
  const lang = $("#lang-select");
  lang.replaceChildren(
    h("option", { value: "" }, `${tr("Automatic")} (${LANGUAGES[browserLanguage()]})`),
    ...Object.entries(LANGUAGES).map(([code, name]) => h("option", { value: code, translate: "no" }, name))); // each in its own language
  lang.value = chosenLanguage();
  lang.addEventListener("change", () => setLanguage(lang.value));
  if (currentLanguage() !== "en") {
    $("#lang-sub").textContent = "Translated by the Codetta team. Better wording is welcome on GitHub.";
  }

  const adv = $("#advanced-toggle");
  adv.checked = state.advanced;
  adv.addEventListener("change", () => { setAdvanced(adv.checked); toast(adv.checked ? "Advanced mode on" : "Advanced mode off"); });

  // Apply dialog
  const d = els.applyDialog;
  d.addEventListener("change", () => { syncApplyUi(); runPreview(); });
  $("#apply-go").addEventListener("click", doApply);

  // Every window: its close buttons (X, Cancel: [data-close]) and a click on the backdrop. All of
  // them, so a new window can't be left without a way out. The confirmation has its own handling.
  for (const dialog of document.querySelectorAll("dialog.sheet:not(#confirm-dialog)")) {
    dialog.addEventListener("click", (e) => {
      if (e.target.closest("[data-close]") || e.target === dialog) closeDialog(dialog);
    });
    // Escape: animate out instead of vanishing.
    dialog.addEventListener("cancel", (e) => { e.preventDefault(); closeDialog(dialog); });
  }

  setupConsole();
  setupTapTime();
  document.addEventListener("keydown", (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === "s" && state.editor) {
      e.preventDefault();
      saveEditor();
    } else if (e.key === "Escape" && state.editor && !document.querySelector("dialog[open]")) {
      closeEditor();
    } else if (e.key === "/" && !e.target.closest("input, textarea, select, [contenteditable]") && !document.querySelector("dialog[open]")) {
      e.preventDefault();
      els.filter.focus();
    }
  });
}


/** What's on screen, as classes on <html> (st-editor, st-selection, st-player, st-scrubber), for the CSS
 *  that makes room for it. "body:has(.now-playing:not([hidden])) …" said the same, but a selector that
 *  looks down from <body> makes the browser check the whole page's styles again on every change
 *  anywhere (the player's clock, a row lighting up): on a phone that was most of each tap's work. */
function watchLayoutState() {
  const root = document.documentElement;
  const fixed = { "st-editor": $("#editor"), "st-player": $("#now-playing") };
  let az = null;
  const sync = () => {
    for (const [cls, el] of Object.entries(fixed)) root.classList.toggle(cls, !!el && !el.hidden);
    root.classList.toggle("st-selection", !$("#selection-bar").hidden || !!$("#pick-bar")); // or the pill for covers and lists (js/multiselect.js)
    const found = document.querySelector(".az-scrubber");
    if (found && found !== az) { az = found; watch.observe(az, { attributes: true, attributeFilter: ["hidden", "class"] }); }
    root.classList.toggle("st-scrubber", !!az && az.isConnected && !az.hidden && !az.classList.contains("az-off") && !az.classList.contains("az-auto") && !az.classList.contains("az-beside"));
  };
  const watch = new MutationObserver(sync); // runs before the next paint: the room is made in the same frame
  for (const el of Object.values(fixed)) if (el) watch.observe(el, { attributes: true, attributeFilter: ["hidden"] });
  watch.observe($("#selection-bar"), { attributes: true, attributeFilter: ["hidden"] });
  watch.observe($("#selection-bar").parentElement, { childList: true });
  watch.observe(document.body, { childList: true }); // the A–Z letters are added later
  sync();
}

# Pudge changelog

## Unreleased

## v0.8.3 — iPhone downloads that go on in the background and straight from the Mac, read-along by the narrator's pauses, better subtitle clocks, and a full code review

Range: [v0.8.2 → v0.8.3](https://github.com/TH1NKFASTER/pudge/compare/v0.8.2...v0.8.3).

These notes are derived from the changes since v0.8.2. The database schema stays at v13. Rebuild the iPhone / iPad app from `ios/` in Xcode for its changes; the Mac release works without it.

### Before you update
- Every Ready episode is looked at once more by the new timing steps, a few at a time in the background; its subtitles stay playable meanwhile, and subtitles you chose yourself are left alone.
- Every light novel paired with an audiobook is aligned again in the background (some 10–20 seconds a book); the old alignment stays in use until then, and alignments of earlier versions are removed.
- Copies of episodes prepared for the iPhone no longer stay on the Mac once the phone has them.

### iPhone and iPad downloads
- Downloads go on when you leave Pudge or lock the screen. On iOS 26 and later iOS keeps Pudge running for them and shows the progress, also on the lock screen; on older iOS and on the iPad, iOS itself takes over from the bytes that are already here, also when it has closed Pudge meanwhile.
- Straight from the Mac: when the router is slow and the Mac is near, episodes, audiobooks, light novels and manga come over a direct Wi-Fi connection between the Mac and the device, as with AirDrop, many times faster. Lost or no faster, the download goes on over the router. Settings → Downloads → Direct Wi‑Fi from the Mac turns it off.
- Episodes tapped one by one come one after another, in the order of the taps and ahead of "Download all"; a waiting episode has Play (from the Mac).
- An episode that has to be re-encoded for the phone is ready sooner and is smaller, and the Mac prepares the likeliest next ones ahead: by how close they are to the last one you began and how lately you played the title. Never while a video plays, while the Mac saves energy, or into the last free space. A film that does not fit on the Mac's disk is refused with the sizes.
- An audiobook has one button, Download: the Mac prepares the book by itself and the download begins when it is ready, also when Pudge was left meanwhile. It needs its own size and 500 MB free, no longer twice its size and 5 GB.

### iPhone and iPad
- The player turns as in YouTube: a full-screen button at the timeline and a swipe up or down on the video, also with the rotation lock on.
- Word colours (Settings): new words that are already in one of your decks, popular new words in none of them (up to rank 30 000 by default; on the Mac in Settings → Light novels → Reader), and the only new word of a sentence (N+1).
- Words are added to a deck without the Mac: straight to Jiten or jpdb, and without a connection as soon as there is one. A word added from the video player gets the frame and the line's audio on its Jiten card. The word card says "Not in a deck" and has Add at the top.
- Review cards name the words written alike with another reading, as on the Mac.
- The anime list offers what the Mac has, also movies, titles watched without Japanese subtitles and finished titles to watch again, and opens several times faster.
- Audiobook player: a volume slider from 0 to 200 %, kept per book; ±15 s stops at a chapter's start; "End of chapter" waits for the end of the chapter jumped to.
- Finish volume, Mark light novel read, Finished and the place in a volume read from the Mac are kept without the Mac and sent later. A progress reset on the Mac is a reset on the phone too, and an audiobook whose files changed goes on at the Mac's place instead of the beginning.
- Settings say when Pudge on the Mac has a new certificate and the device has to be connected again.

### Light novels with audiobooks
- The text follows the narrator's own pauses, measured in the audio for the whole book at once. On 20 books, 99.7 % of 4679 checked sentence beginnings are within 0.3 s of the voice (83 % before), and chapters that began at the wrong place went from 15 % to under 3 %.
- Audiobook files numbered with kanji are heard in their order (they could play as chapter 1, 3, 2); the place and the bookmarks move with them.
- Music between the first lines of a chapter no longer counts as reading.

### Subtitles
- An episode whose clock changes on the way (a longer pause, an opening cut in another way) changes from one clock to the next between the right two lines; up to 24 lines beside the change came some 5 s off.
- One way of aligning for a single candidate file and for several: a single file gets every check too, and one that turns out to be of another episode or another cut is refused instead of being offered as it came.
- Cold opens made mostly of gasps and cries, after a music mark, or in files timed for this very release get their own clock.
- The check for better subtitles compares where the lines are, on the video's own track, not only the scores, and never takes a worse file. The last episode of a season is looked for as often as any new one.
- A timing set on the phone is no longer erased by mpv or moved to another subtitle, and a re-timed or replaced subtitle no longer keeps the old delay.

### Release search and downloads
- Split cours: Part 2 is no longer offered or downloaded from the episodes of Part 1, and Planning looks for episode 1 from the premiere on.
- Release names read at the same time no longer mix their titles, groups and episodes. "Show 13 - 24" is a pack, NCOPa / NCOPb are extras, and a name that ends in a dash no longer stops a scan.
- A qBittorrent download is never deleted because its status did not come, and a refused login waits instead of running into qBittorrent's ban.
- A finished download can be removed while Pudge's torrent client is stopped, a title dropped while Torrents are off stops downloading at the next On, and records of files that went away long ago are forgotten.

### Anime and AniList
- A file with two episodes counts for both of them; movies and one-part specials are episode 1 whatever their file is called.
- A watch outlives its file: an episode replaced by a better release, or deleted, keeps its place and its watch.
- Changes made while AniList is away are sent in the order they were made, a newer status or score is never lost to an older one, and a progress reset takes back what was still waiting to be sent.
- A completed movie watched again is Completed again after it.

### Review gate and study
- A card reviewed elsewhere since it was offered is not graded twice, and Undo does not take back a newer review.

### Reading
- The audiobook and light-novel lists stand still while a book is analysed.
- Light novels: a title that is a number ("86") is found on Jiten, Find goes through its hits in the order of the text, and pairing an audiobook from the shelf no longer starts the novel on AniList.
- Manga: the AniList window of a volume offers Unlink again, and a CBZ replaced by one with other pages is read anew.

### A lighter Pudge
- On a large library the window gets 0.6 MB a refresh instead of 2.8, the same subtitle files are not aligned again every day, and backups leave deleted rows out.
- The window and the server for the iPhone start at once also where DNS does not answer (they waited half a minute for it).
- Started in the background by an installer, Pudge does its scheduled work without a window. While an iPhone or iPad uses it, macOS no longer slows it down (App Nap).

### Reliability
- The whole code was reviewed again, against real libraries and logs. Preparing an episode and playing a video run in steps of their own instead of functions of more than a thousand lines, checked to do the same as before.
- Errors that left no trace get a line in the log, with the place and the error and without passwords, tokens or keys: some 280 of them, and every failed or refused call of the window.

## v0.8.2 — Study on the iPhone without the Mac, steadier subtitle timing and release names, word lists, and five review rounds

Range: [v0.8.1 → v0.8.2](https://github.com/TH1NKFASTER/pudge/compare/v0.8.1...v0.8.2).

These notes are derived from the changes since v0.8.1. The database schema stays at v13. Rebuild the iPhone / iPad app from `ios/` in Xcode for its changes; the Mac release works without it.

### Before you update
- Ready episodes prepared by older final timing steps are prepared again in the background, once per change; their subtitles stay playable meanwhile. Watched episodes and subtitles you chose yourself are left alone.
- Jimaku archives are unpacked again the first time each one is needed (a new cache layout).

### iPhone and iPad
- Study without the Mac with your own Jiten or jpdb key, or the Mac's key copied to the phone; jpdb word colours on the phone.
- Review cards before an episode: the word and its answer side by side in landscape, Undo of the previous grade as on the Mac, the next card at once with the grade sent behind it, and reviews left unfinished asked for again.
- EPUB and CBZ files picked in Files go into the Mac's library (a cut upload goes on from what arrived).
- Audiobook player: the current chapter is marked on the timeline with its time left, chapter rows fill as they are listened, and Mark finished sits in the player, on the book and on its card (it asks first when more than 5 minutes are left).
- Read-along highlights names and other words the dictionary does not know, and keeps the spoken text between 10 % and 90 % of the screen.
- The headphones and the lock screen follow what is open: Done forgets a paused audiobook, an episode takes Now Playing, and it plays on behind Control Center.
- The word card fits the compact landscape panel; the video player follows the phone upright; card states fit on two lines and a download says "Preparing on the Mac" first.
- The app builds without Xcode warnings of its own.

### Subtitles
- A numbered later season of a long-running show finds Jimaku files numbered on from the prequel (Black Clover 2nd Season episode 8 is Jimaku 178), also when exact season rules keep the season local.
- Cold opens before an opening without music marks are timed from the dialogue gap and the video's own non-Japanese track; lines clamped to the file start get their places back.
- Jimaku season packs, VobSub subtitles, very long file names and archive unpacking are steadier; a subtitle you chose is kept through rebuilds.
- Double episodes, furigana, speaker labels and Chinese-text hints are read more carefully; the quality of OCR subtitles is kept with their file.

### Release search
- Release names were checked against more than 50 000 real names and the misses fixed: codecs, bit depth, audio channels, years, resolutions and volumes are no longer taken for episodes; `S01E08v2`, Chinese 第1话 markers, four-digit packs, movie numbers and a bare year after the title are read right.

### Review gate and study
- Words spelled alike say "Don't confuse with" on their cards; card pictures are taller and open large on a click or a pinch.
- A grade whose answer never came is settled later from Jiten's history instead of staying uncounted, and a grade that may have reached Jiten is never sent twice.
- The gate lets the episode play when Jiten is down, and due cards Jiten refuses are left out of the episode's target.

### Word lists and Statistics
- Word lists (Statistics → "Met often, not in deck", an episode's new words): one tidy row per word, meanings blurred until the pointer is on them, add and grade in one click, the checked words added with one grade, and every control on one line. The Jiten check runs by itself; names Jiten spells out are hidden with the other names.
- Statistics answers a period switch at once: answers are kept while nothing they were built from changed, and the other period buttons are built in the background.

### Reading
- Visual novels: words wrapped over two rows are recognised, the page no longer redraws all the time, text that grows line by line (Umineko) is read sooner, and Translate / Explain grammar work on the whole text (the translation closes with ×). The Screen text window has the same buttons.
- Manga: page sizes of WebP pages, a failed re-read keeps the cache, and volumes of a series stay together; the phone's reading packages keep their place.
- Audiobooks: chapters are filled by listening on the Mac, the sleep timer survives Play, and a finished book starts again from the beginning.

### Window and focus
- A full-screen video leaves full screen before it closes: no other app's Space flashes in between.
- After a video closes Pudge stays in front unless you switched away, the app you were using keeps the focus when the video closed while you were elsewhere, and Cmd+Tab brings the video back.
- A card still downloading or waiting for subtitles no longer offers Make audiobook or Episode words.

### Reliability and security
- An archive's member names are never read as options by the unpacker.
- The app's own loops start again after a refused update or a restore; pages keep polling after one failed request; dialogs leave their spinner when the first request fails.
- Five line-by-line review rounds of the changes since 0.8.1 (Jiten transport errors, places synced between devices, torrents, AniList links, archive limits and more).

## v0.8.1 — Watch from the Mac on iPhone and iPad, subtitle timing to 0.01 s, anime audiobooks, a lighter Pudge, and six review rounds

Range: [v0.8.0 → v0.8.1](https://github.com/TH1NKFASTER/pudge/compare/v0.8.0...v0.8.1).

These notes are derived from the complete source diff against v0.8.0. The database schema stays at v13. The iPhone / iPad app is built from `ios/` in Xcode and now runs on iOS / iPadOS 17 and later; the Mac release works without it.

### Before you update
- Pudge no longer comes with built-in torrent search or release feed addresses. Add your release search site, its mirrors and the weekly release feed in Settings → Sources; until then searches say "Add a release source in Settings → Sources." instead of failing. Backups include the release sources.
- mpv is optional: the installer no longer installs it (about 1 GB with Homebrew's dependencies). The setup guide, the first episode or audiobook you play and `pudge --doctor` offer to install it; an mpv you installed with Homebrew later is found.
- Google Translate for selected text is a setting now: off for new installs, kept on for existing ones.
- Python packages are much smaller: speech recognition runs on Whisper without torch, packages older versions needed are removed, and pip/uv download caches are no longer kept (about 1 GB less on disk).

### iPhone and iPad
- **Watch** plays any episode straight from the Mac over the local network, with a playhead cache; a download can be played while it comes, and the position bar shows what is already on the device. Downloads offer qualities, resume after the Mac restarts and keep one copy per episode.
- Handoff between the iPad (or iPhone) and the Mac: the position follows live while playing, pausing, seeking or going to the background, and a watched episode counts once across devices.
- The player: Skip OP/ED, a compact timing wheel and separate subtitle timing / size panels, line skip, gestures in one zone only, controls that hide after 5 seconds, closing at the episode end, and a player that stays open while the Mac restarts. Subtitle words are selectable like native text (handles, loupe, double / triple tap).
- The anime list follows the Mac while the app is in front (every 15 s while the Mac prepares something, else 90 s), split like the Mac into New episodes ready, Completed & ready, Caught up and Waiting on the Mac. A card's Play opens the nearest episode, here or on the Mac. After the final episode a score wheel appears, as on the Mac.
- Grammar chat: Explain grammar in the light-novel reader, the word card and manga text boxes, with answers drawn from Markdown (code with Copy, lists, headings, links).
- Light novels: the Mac's "read up to here" marker, and reading along with the audiobook opens full screen from the player and keeps the spoken line in the middle, one line at a time.
- Manga: two-page spreads in landscape, paired the same way as on the Mac; "Hide text box outlines" is remembered.
- Audiobooks: Finished shows on cards and offers to mark the linked light novel read; books the Mac prepares on request show their cover and join their series.
- Statistics open at once (the Mac keeps them built); long offline listening counts correctly.
- A downloaded episode watched on the Mac or another device is deleted after the usual delay, like one watched here (it stayed for good); opening it here again keeps it while you watch.
- Library grids keep the app width after rotation; Settings → Storage accounts for every file and clears leftovers; graded words recolour at once.
- Safer pairing: a pairing link opened from outside the app asks first and shows the Mac, its address and any certificate change. A device on the Wi-Fi that is not paired can no longer tie up the Mac's iPhone server, and the Mac's Bonjour name no longer shows its ID.
- Sync: newer reading places from the phone are no longer dropped as "older", watched marks and places survive deleting a download, switching Macs and temporary Mac errors, and a phone restored from a backup keeps syncing.

### Subtitles
- Subtitle timing is exact to 0.01 s instead of the 0.25–1 s grid the timeline used, on a benchmark of real episodes and on 70+ synthetic episodes with a known true clock.
- TV captures and cut broadcasts: pre-roll minutes, ad breaks, cut openings and endings, cold opens before the opening and small cuts between two clocks now each get their own clock, checked against the video's speech and the Japanese transcript. A map on several clocks a few seconds apart is checked against the speech clock and replaced only when it is clearly better.
- The second Jimaku file is synced too and kept when it matches better; the preferred source (WEB, then BD, TV; SRT first) is synced instead of a second choice. Machine-translated Japanese subtitles are a last resort.
- An untagged subtitle track of the video is used as the timing reference; a Japanese audio track that starts after the video, Shift-JIS / CP932 / UTF-16 / EUC-JP / ISO-2022-JP files, SRTs with missing blank lines and videos with several audio tracks are all handled.
- A fresh rebuild keeps the current subtitles until it has new ones, and rebuild fixes also reach episodes prepared by older versions. "Use subtitle file as is" plays a chosen file without re-timing it, and mpv lists the original files as extra tracks.
- When no timing can be trusted but the subtitles are this exact episode, they are shown marked as not aligned instead of not at all. Three failed speech checks in a row, not one, make an episode "Action required".

### Playback and mpv
- Line keys: replay the line, previous / next line and auto-pause at the end of each line (only replay is bound by default, Ctrl+R; the others in Settings → Shortcuts).
- A subtitle delay set with z/x is remembered for that video, and a delay you set on two or more episodes of the same release starts the next one.
- Opening / ending skip works for weekly shows watched one at a time and for an episode played right after its download; an opening with a few different seconds is still found whole, and one title can no longer stall detection for the others.
- Clicking the card of an episode already open in mpv brings mpv to the front. JitenMPV is started again when its program crashes.
- "Play next" starts at the next unwatched episode; Ctrl+A in mpv is never counted twice.

### Review gate and Jiten
- Grades before an episode save in the background, one after another, so the next card can be graded at once. A grade held back by Pudge's Jiten budget is sent again instead of being lost, and ⌘Z goes back to the right card.
- Every Jiten request goes through one shared budget (150 requests and 180k characters a minute across Pudge's processes). The sidebar card no longer changes, or refetches, while the gate grades other cards.
- Words written without kanji get no second line of kana, furigana covers digits that belong to a word (１０万), and Jiten's bracket readings are no longer wrapped twice. The pitch line stays centred under the word.

### Anime
- **Make audiobook…** turns downloaded episodes, or the whole anime, into an audiobook (the Japanese audio, without the opening and ending) whose prepared subtitles become its read-along text. The Mac audiobook player has a Text panel for it and for a linked light novel.
- **Episode words…** shows the known share and the most frequent new words of one episode or all of them, with "Add checked words to the deck"; Statistics adds "Met often, not in deck".
- Library folders: a folder of anime dropped on the window is added from anywhere; finished titles you are not watching show under Completed & ready; S2 / Season N / S00 files go to their own entries; renaming or moving a video keeps its place, watched mark and subtitles; NCOP / NCED / PV and bonus files stay extras.
- Extra files of a batch (an OVA, a special, a movie, NCOP / NCED) go to Action required with Keep and Delete; Keep gives an OVA or movie its own title.
- While AniList is down or refuses requests, watched episodes, Watching / Planning / Drop / Delete / Keep and scores work locally and are sent later. A file Pudge could not match offers "Identify…".
- Home builds faster on large libraries; a downloading movie or one-episode title shows with its progress; "Weekly load" counts the episodes your personal schedules unlock in the next 7 days.

### Downloads and torrents
- Planning downloads a season all together or not at all, stops when a pack does not fit, searches premieres missed while Pudge was closed, offers season packs of a full drop, and gives movies and one-episode titles Auto-download. "Later" only closes the offers; "Not interested" dismisses one for good. Cinema recordings are skipped unless you allow them.
- Release search: far fewer queries per episode, a per-host pause, unmarked season packs, named second seasons, TV + Specials packs, titles that end in a number and decimal titles (2.5-jigen no Ririsa) are found; SeaDex works again.
- Season packs: once seeding ends, the torrent is removed (files kept) and watched episodes are deleted one by one. Torrent On resumes what Pudge paused, and rewatch downloads stay until they are watched.
- The downloads window is a sortable table; percentages no longer step back and the ETA no longer disappears.
- aria2: Pudge trusts only its own aria2 on its port, a race tries more packs and drops candidates that never send data, a batch that finished just before aria2 stopped reaches the library, and leftovers of removed candidates are cleaned up. A stopped aria2 no longer blocks new episodes.
- qBittorrent: reading a torrent's file list never deletes a torrent you have, logins and keys go only to the address in Settings, and downloading a light-novel volume never touches an existing torrent.
- Upgrades: no "upgrade" to the same WEB stream; an old copy without Japanese subtitles is replaced at once.

### Light novels, manga and audiobooks
- Dropping several books adds every one with a per-file summary and a highlight; a series that got new volumes shows "+N new". The light-novel screen also takes a dropped audiobook.
- Hover furigana works for readings like 幸[さいわ]い, kanji next to each other share one reading, and a word no longer breaks across lines. Paragraphs Jiten left unparsed are asked again, at most once a week.
- The reading assistant can dock to an edge of the light-novel reader.
- EPUB import is faster and safer: huge or malicious files are refused, prologues before the first chapter link are kept, Sigil-made tables of contents work, and legacy-encoded EPUB / TXT files are read. Same-title imports ask Keep both / Replace.
- Manga: folders are read in place (no copy into Pudge's data folder), moved volumes can be found again, two-page mode pairs pages like a printed book and straightens scans, and OCR results take a sixth of the space.
- Audiobooks: multi-disc folders become one book and collections one book per title; audio that reads another book is refused; speech recognition gives way to playback; a transcript survives deleting and adding the same files again. Volumes whose titles differ only by an imprint or 〜 / ～ are one series, on the Mac and on the phone.

### Statistics and personal schedules
- A "Reading speed" card (characters per minute by day or week); Custom periods work.
- Personal schedules count episodes watched elsewhere and use the same watched rule as AniList.

### A lighter Pudge
- The window runs in its own process, which ends 5 minutes after the window is closed (30 seconds in the experimental Low RAM mode, which also keeps pages lighter); the AniList refresh, Statistics and opening / ending detection run in short-lived worker processes. The log has an hourly memory line.
- A background launch (an installer's relaunch) never takes the screen; "Update now" reopens with its window and keeps Torrents On.
- The library database is compacted, local copies are smaller and kept for a shorter time, and every cache has a limit.

### Reliability, privacy and security
- Six review rounds went over the whole code: user files are never deleted by mistake, an unplugged library disk no longer stops a start or a cleanup pass, one odd file no longer ends a pass, and many crashes, races and slow paths are fixed.
- Pudge's data, settings, caches and logs are readable by your macOS account only; the window's local server answers only Pudge's own windows; saved keys and passwords are no longer sent to the window; proxy passwords and prefixed secrets are scrubbed from logs and debug exports.
- Updates: a failed or interrupted update puts back both Pudge and its Python packages and reopens Pudge; the Dock no longer restarts on every update.
- A damaged library database or config.toml no longer stops Pudge from opening; it offers a restore or names the line to fix.
- The Jimaku trial that comes with Pudge lasts 7 days.

## v0.8.0 — Pudge for iPhone, English and Russian interface, statistics for every medium, and safer downloads and cleanup

Range: [0.7.30 → v0.8.0](https://github.com/TH1NKFASTER/pudge/compare/0.7.30...v0.8.0).

These notes are derived from the complete source diff against 0.7.30. The database schema stays at v13. The iPhone / iPad app is built from `ios/` in Xcode; the Mac release works without it.

### Pudge for iPhone and iPad
- Added a native iPhone / iPad app that works with the Mac over the local network: audiobooks, episodes, light novels, manga and statistics, with downloads for offline use. Its tabs follow the Mac's sidebar (Anime, Light Novels, Manga, Audiobooks, Statistics; Settings behind the gear).
- Pairing: Settings → iPhone / iPad → "Show pairing code" shows a QR code valid for 10 minutes. When a device scans it, the Mac asks Allow / Deny and shows a six-digit code that the device shows too — allow only if they match. The connection is HTTPS with a pinned certificate; Settings lists when each device was paired and last seen, and revoking a device (or turning the connection off) stops its transfers at once.
- The QR code lists every local address of the Mac (Wi-Fi, Ethernet …) and the phone tries them in order, so a full-tunnel VPN or two networks no longer give an unreachable address. The Mac serves phones only on private local-network addresses and advertises itself over Bonjour only there.
- Pairing with another Mac (a new Mac, or Pudge reinstalled) offers "Switch to this Mac": unsent changes go to the previous Mac first if it answers, otherwise they move to the new Mac where they can and the rest is dropped with a count shown. "Connect another Mac" is in the phone's Settings.
- Audiobooks: the Mac serves its catalog (natively playable files in place, other codecs as an AAC copy) with resumable, SHA-256-checked downloads. Position, Finished and bookmarks are shared; an offline branch becomes an explicit choice instead of the larger position winning. "Continue here from iPhone" hands over playback, and audiobooks imported on the phone can be archived to the Mac with a verified receipt before the phone frees space.
- Several devices with one Mac: the audiobook card shows one yellow mark per device on the seek bar (position, device and time on hover), choosing one applies everywhere, and one device can take over a book another one is playing. A place saved offline and sent later never replaces a newer one. Start over asks first and keeps Finished; Mark unfinished clears Finished on every device.
- Light novels open like the Mac reader: furigana, word colours and the Mac's mark style (refreshed each time a reader opens), illustrations from the Mac (blurred until tapped when the Mac blurs them). Tapping a word shows its meanings with grade and deck controls right under it; reviews and adds go through the Mac, which stays the only sender. A long press selects text with Copy, Look Up and Listen from Here.
- Read along: "Listen from here" plays the linked audiobook from a word or paragraph, the spoken word is highlighted, the reader follows the audio across chapters and has its own audio controls and speed menu; the bars hide while following and come back on touch.
- Manga: pages with the Mac's OCR text boxes (tap a box to split it into words), pinch or double-tap zoom, and "Get OCR", which asks the Mac to OCR the whole volume and shows its progress; a half-done OCR is never passed on.
- Episodes with ready Japanese subtitles are prepared on the Mac as an iPhone-compatible MP4 (video copied when possible, Japanese audio track), downloaded and played offline with tappable subtitle words, line skip and timing controls. Subtitles use the look set in the Jiten mpv extension. The Mac's review gate runs before an episode, and an episode watched on the phone counts on AniList and in the personal schedule by the same rules as in mpv.
- Episode downloads no longer fail with a network error when Wi-Fi stalls for a few seconds; a cut download resumes where it stopped, and a copy the Mac removed meanwhile is prepared again. The Mac keeps prepared copies up to 16 GB and never removes one a phone asked for in the last 2 hours or is downloading, so a whole season can be queued.
- Offline: light novels and manga volumes download with a button (or a long press) and open without the Mac with word colours, meanings, illustrations and text boxes; an audiobook brings its linked light novel along. Without the Mac, downloaded episodes and audiobooks open at once and tapped words show the meanings saved at the last update with a "may be outdated" mark. Downloaded volumes are checked for changes every few hours and updated in place; Settings → Storage lists and removes them. Volumes deleted on the Mac stay marked "Deleted on the Mac" for a week.
- Word colours on the phone match the Mac reader: texts reach the phone with the words' live Jiten states (a slow Jiten never holds the phone more than 3 seconds).
- Statistics: listening, reading and watching on the device count on the Mac with the same rules (time is sampled every 5 seconds, also offline for up to 30 days; time spent on the same work on the Mac and the phone at the same moment counts once). A phone clock running ahead is corrected; statistics the Mac does not accept stay on the phone with the reason and "Send again". The phone's Statistics shows the same stacked chart and fun stats as the Mac.

### English and Russian interface
- Every text of the windows, mpv messages, notifications and console output comes from one catalog per language (`pudge/web/locales.en.js`, `locales.ru.js`), so Settings → Language switches all of it. Counts use real plural forms in both languages.
- Errors are produced in English and shown in the interface language (Russian messages saved by older versions are translated too); logs are English only. Settings search finds a setting by its English or Russian name.
- Switching to Russian shows a one-time notice that the Russian translation has not been checked yet. The iPhone app stays English.

### Statistics
- Each day's bar is split into coloured blocks by content type (anime, light novel, manga, audiobook, visual novel, LN + audio, simultaneous). The time chips under the chart are the legend: hovering or focusing one shows only its blocks, a click keeps it. Types with nothing in the period are left out.
- Overview shows fun stats for the selected period, format and work: longest streak, busiest day, longest session, most time, anime episodes, light-novel reading speed, manga pace, and words met / different / new.
- Word statistics now cover anime (the subtitle lines shown while you watched), manga (the text boxes of the pages you looked at) and visual novels (the lines a capture read) as well as light novels. Jiten parses the text in the background; until it is done Statistics says how much is still being counted.
- A watched movie or one-part special counts with its real watch time; a session crossing the 7/30-day boundary is judged as a whole; two books that carry the same AniList volume are no longer merged.
- Reports are faster (history before the period is kept as summaries, about 12× faster on a 30 000-event history), the page fits a narrow window, and a page whose script failed to load says so with Retry instead of staying blank.

### Home and anime
- The anime menu offers **Delete** for a title with downloaded episodes (schedules its files for deletion and asks which list status to keep) and a red **Drop** for one without (sets Dropped, stops automatic downloads and cancels unfinished torrents). Such titles move to a new "Deleting soon" group that shows when the files go; **Keep** there cancels the deletion and restores the previous state. Deleted episodes are not downloaded again automatically ("Allow re-downloading deleted episodes" in the title's menu).
- An episode being watched no longer flicks between Continue watching and New episodes ready. Recently watched cards say just "Episode N". A Home card waiting for subtitles opens "Why not ready?" (with "Watch without Japanese subtitles"), cards have a "⋯" menu, and Open AniList works from Continue watching.
- Moving an airing show from Planning to Watching downloads its next episode instead of searching for a season pack.
- Two episodes in one file (`Show - 01-02`, `05 ~ 06`, `S01E01-E02`) are supported: a single-episode release is preferred, a double is taken only when no single exists (and not sooner than 10 minutes after it appeared). The file counts as both episodes everywhere, each half gets its own Jimaku subtitles, the first episode counts on AniList when playback reaches the second, and the file is queued for deletion only after the second.
- Personal schedules: changing the interval of a running schedule counts from the episode watched last, keeps already released episodes and opens at most one new episode at once. The score prompt after the final episode also appears when the schedule reported it watched first.
- Release numbering: split-stage titles learn an uploader's continuous numbering when you pick such a release by hand ("Forget release numbering rules" in the menu); when the external index and AniList disagree only the alternative numbers are distrusted; a single episode numbered across seasons (S03E49) is no longer taken for a season pack; a multi-episode ONA/OVA season no longer takes subtitles from the previous season's Jimaku entry.
- AniList no longer stays an episode behind: an episode watched past the counting point is also counted when mpv closes, and one that could not reach AniList is sent at the next refresh. A 429 waits for Retry-After with the cool-down shared by the window, agent and CLI.
- The empty Anime and Manga pages say what they show and offer one action (Add a title to Planning, Import a folder).

### Downloads, disk space and cleanup
- Automatic downloads keep a reserve free on the download disk (20 GB or 5 %, whichever is more; `disk_free_reserve_gb` sets your own), count torrents still downloading, and take a release of unknown size only when a typical episode fits. A notice at the top of the window says when downloads pause for space; Settings → Library shows the free space and the size of Pudge's caches.
- Subtitle caches and iPhone copies are trimmed by size and age, and an episode's cached files go once it leaves the library.
- Quality upgrades download again: the better release is added even while the old one seeds, an upgrade is recorded only when its torrent was added, one not finished within 7 days expires, and the old file is replaced only once the new one is Ready with Japanese subtitles. A release you pick yourself for an episode you already have is downloaded and replaces the old copy the same way.
- A torrent with a single video file is one episode even when it was added as a pack, and a pack blocks only the episodes its files hold; when an existing torrent covers an episode, the log says which one instead of "no suitable release found".
- Watched folders import every episode: a series is looked up on AniList once, titles you already have are matched without AniList, and files not looked up yet keep their place until the next scan.
- Cleanup: episodes AniList already counts are deleted after the usual delay, a batch torrent is no longer deleted after one watched episode (only its due files go until all are due), and leftover folders and .torrent files go too. Rewatching keeps the files.
- Unplugging an external drive no longer makes Pudge forget its episodes; a file deleted outside Pudge is forgotten only after "Delete hours after watching". While AniList cannot be reached nothing is deleted; aria2 downloads are deleted even after aria2 stopped for being idle, and a failed deletion is retried after 30 minutes.
- One episode whose earlier download attempt was interrupted no longer stops the whole background pass ("Unconfirmed acquisition candidates must be recovered before retry").
- Manual Nyaa search runs its queries in parallel under a 30-second deadline and answers a repeated query from memory for 5 minutes; mirrors that do not report seeders are "unknown", not "dead". A Planning entry added on its premiere day is still searched.

### Torrents
- Torrent Off answers at once and shows "Stopping…" until the torrents are stopped, instead of sometimes timing out and flipping back to On. The switch no longer shows "Refreshing rates…" while speeds are not known yet.
- Pudge opens at once with many torrents and qBittorrent closed: its torrents are paused in the background in one request. A closed qBittorrent is searched for with backoff (10 s … 5 minutes) instead of every 2 seconds, one long-lived client keeps its session, and status polls no longer relaunch a qBittorrent you closed.
- Downloads that cannot move are checked once a minute instead of every 2 seconds, with one log summary every 5 minutes, so the log keeps days of history. Torrent traffic is read every 2 seconds only while something downloads or seeds.
- aria2 no longer preallocates files, talks to at most 30 peers per torrent and stops after 10 idle minutes; a recovered download is complete only when no `.aria2` control file remains.

### Playback and subtitles
- Settings → Advanced → Sound in mpv → "Turn off spatial audio" plays 5.1/7.1 audio as stereo (macOS renders surround audio spatially in AirPods even with Spatial Audio off).
- Openings and endings: one setting, "Skip button in mpv". The button shows during the first 5 seconds of an opening or ending; detection runs only while it is on, and automatic skipping is removed. Pudge keeps small fingerprints of each watched anime's opening and ending (about 10 KB), so new episodes are matched without an earlier episode on disk; a mid-season change is learned as a variant.
- Translations no longer go to Google when the LLM is on (Google only when the LLM is off, or as an optional, labelled fallback). Subtitle translations are prepared only for the next 8 lines while playing, are found by the translation you ask for in mpv, and are off for a remote or paid LLM unless turned on.
- Subtitles from a TV source with a longer break at the opening no longer show the pre-opening dialogue about 10 seconds late; affected episodes are prepared again automatically.
- mpv uses VideoToolbox hardware decoding unless your mpv arguments or mpv.conf choose `hwdec`.
- Jimaku: when Jimaku refuses the shared trial key or your own key, or the 48-hour trial ends, a notice explains why and takes your own key (checked before it is saved); a refused key no longer fails the episode — Jimaku is skipped and other sources are still used. One file list per entry (cached 2 minutes) answers most episodes.
- Review gate before an episode: the episode starts when the gate closes at once (nothing to review, or Jiten is down), and words show their kanji with furigana when revealed.

### Light novels and audiobooks
- Scrolling past the end of a chapter opens the next one, like a two-finger back/forward swipe in Firefox (and past the start, the previous one); a second swipe right after the first works at once, inertia and single wheel notches do not turn the page, and vertical text opens a chapter at its start. Reader appearance changes apply to every chapter opened afterwards.
- Selecting a sentence offers Translate and Explain grammar side by side (T and G); nothing is sent to the LLM until you ask, and the popup closes with Escape or a click outside.
- "Edit volume and series…" in the card menu fixes a volume or series by hand. Volume detection reads kanji numerals (第十二巻), 上/中/下, 第N部 parts and the EPUB title, and no longer cuts long numbers out of titles. Light novel ↔ audiobook auto-linking is stricter for titles contained in longer ones.
- Furigana of a word with several kanji spans all of them. Listening together: the first word lights up after a silent start, a seek jumps at once, and the highlight stays with the voice after speed or reader-setting changes.
- Audiobooks: Finished is set only by reaching the end; "Mark unfinished" asks first. Transcription keeps one speech-recognition process for the whole book, LN ↔ audiobook alignment runs in its own process, and transcripts are keyed by audio content, so renaming a file no longer costs hours of STT.
- Covers fall back to the full cover and AniList's when the cached file is missing; progress bars are easy to hover; a chapter that fails to preload shows an error only when opened.

### Manga and Mokuro OCR
- Manga OCR uses Mokuro only. Pudge's own engine (Apple Vision + MangaOCR) and its setting are removed; pages it recognized are read again by Mokuro, and manual OCR editing (moving, merging, splitting, hand-added regions, OCR corrections) is removed — pages show the text as Mokuro recognized it.
- Mokuro installs a tested set of versions. Update Mokuro first asks the package index whether a newer Mokuro or MangaOCR exists, installs it beside the working one, checks it and switches only when the check passes; repair puts back the last good versions. Settings show the versions and when they were checked. "Mokuro Python" can point at an existing Mokuro environment.
- Mokuro stays loaded between pages (about 1 s per page after the first), opening an unfinished volume OCRs its missing pages on mains power page by page from the current page, and optional background OCR of the whole library runs only on mains power while the window is not in front.
- Recognition quality: katakana misreads are corrected from the series' other volumes, unreliable small print is outlined and left out of word statistics, furigana lines are removed, text is split into per-character boxes so word lookup and colouring work, and boxes overhanging the page no longer fail an import.
- Explain bubble (LLM) in a bubble's menu; adding a word to Jiten attaches the page image and sentence (Jiten+); Reader settings → Volume words… shows what you know and the most frequent new words; Import Mokuro is in a volume's menu; the series shelf shows each volume's difficulty and length.
- The OCR debug overlay button stays out of the toolbar until Shift+D. Manga made from dropped image folders is stored beside the library instead of ~/Library/Caches.

### Visual novels
- A system-wide shortcut (⌘⌥⇧V by default) opens a small always-on-top "Screen text" window beside the game with the text read from the game window; words open the Jiten card as in the light-novel reader, and the text is read again when the next line appears. Word cards follow the light-novel reader's click/hover setting, and cards, translations and explanations are never cut off by the small window.
- Games run through CrossOver / Wine can be read: when their window sends no picture, Pudge reads that part of the screen instead and follows the window.
- Adding a word from a visual novel attaches the game picture as the card's picture (Jiten+). The Visual novels page explains how to start a capture.

### Jiten, word colours and reviews
- Word colours follow Jiten's nine states — New, Not in deck, Young, Mature, Mastered, Due, Blacklisted, Suspended, Redundant — each with its own colour row and a real default colour. Due wins over every other state. "Load colors from Jiten profile" fills the rows from your Jiten profile, each picker offers the other states' colours, only the swatch opens the picker, and chosen colours survive a restart.
- A review or add Jiten did not confirm is no longer sent twice (grading again within 10 minutes resends the same review; an unconfirmed add is shown as "not confirmed"). Mining from a review adds a word only when Jiten said which decks it is in.
- Fixed "Jiten HTTP 400" when mining with a custom sentence: the word is marked and the sentence cut around it to Jiten's 150 characters; Jiten's own reason is shown when it refuses something.
- Review gate: a card reviewed directly in Jiten counts as done, a lost answer is asked again, and when no review can be given the episode, chapter or manga part opens directly. The Jiten and jpdb tokens are stored in the macOS Keychain.

### Backup, restore and safety
- Restoring a backup can be undone: the library just before a restore is kept (the last 3) and a daily copy is kept in the background (the last 7). Settings → Maintenance → "Restore selected copy" puts one back; Safe Mode restores the newest with one button.
- Restore is refused while a video player is open, mpv's helpers wait while a restore replaces the library, a full backup includes the Mac's iPhone identity, and a restore no longer brings back a revoked device or rolls a device's newer place back.
- A syntax error in config.toml starts Pudge with defaults in Safe Mode, names the broken line and keeps a copy; a typo in a value logs a warning and uses the default.
- Security: the window's pages can call only Pudge's own actions and load no scripts from the internet; secrets written to the Keychain are not visible in the process list; shell hooks are set only in config.toml; update downloads have size limits.
- Only one Pudge window runs per data folder; debug exports are kept for a week with secrets removed; history older than 5 days is pruned daily.

### Settings and interface
- Saving Settings no longer restarts Pudge's services: a playing audiobook keeps playing and running jobs keep running.
- Settings open faster, collapsible groups are indented, a disabled control says why on hover, the AniList access-key step appears after the Client ID, and Settings show "Loading settings…" until ready.
- The sidebar status line shows what is running and the last error and clears itself after 30 seconds; at most three toasts show at a time; dialogs take and return keyboard focus; window errors are written to the log; release and AniList pop-ups wait while a reader or review is open.
- Darker accent colour with readable white text, the theme's accent on borders and progress bars, and the same header height on every page.
- Removing a torrent from the client and the sidebar refresh that searches and downloads new episodes ask for confirmation first.
- Settings → Maintenance → Open diagnostics → "Copy diagnostics" copies build, system, power and recent log lines (secrets removed) for a bug report.

### Performance, energy and memory
- Library changes are pushed to the window instead of polled; library scans and background passes reuse one SQLite connection; SQLite uses WAL with `synchronous=NORMAL`; the Home state is about 46 % smaller and is rebuilt only when something visible changed.
- Background subtitle preparation, transcription and OCR run at low CPU priority; on mains power subtitle candidates are checked 2–3 at a time in separate processes; identical subtitle candidates are aligned once.
- Playback keeps one connection to mpv and checks its helper processes only when playback starts and ends; hidden-window ticks are skipped; energy diagnostics follow the `[diagnostics]` settings.
- Less memory: only two audiobook alignments stay loaded, covers use small library copies, manga pages and covers are served by URL instead of base64, and idle floating players and audiobook players are closed.

### Removed
- The browser companion (`/companion/`, its plain-HTTP API and streaming): the iPhone app replaces it; the `[companion]` config section is ignored and its video cache deleted.
- The old Tk settings window (`pudge --settings`); use Settings in the Pudge window.
- Pudge's own manga OCR engine, manual OCR editing, and automatic skipping of openings and endings.

### Installer, updates and development
- install.sh from a checkout installs the hash-checked versions exported from uv.lock (installing uv with Homebrew if needed) and is quiet: no requirement lists with hashes and no "Requirement already satisfied" lines; errors and warnings still show.
- CI and release checks install with `uv sync --locked`; lint runs on Linux with ruff and mypy at the pinned versions; `make install-dev` syncs uv.lock.
- Irodori TTS records the exact commit it installed and its last good commit; Update Irodori asks GitHub first, checks the updated server and goes back to the last good commit if it does not start.
- Releases are published as before 0.7.30: a `Pudge vX.Y.Z` commit, a `vX.Y.Z` tag and the `pudge-macos-vX.Y.Z.zip` archive with its `.sha256`. `make release` turns the local commits since the last release into that one commit, so GitHub gets one commit per release.
- Updating a development install from Settings is no longer blocked by the changes Xcode makes to the iPhone project (`ios/`).
- CI runs on machines without FFmpeg: tests that need it are skipped there, and the macOS smoke step runs the current SRT fallback tests.
- The release test batches give each test file a short temporary folder, so Unix-socket tests fit macOS's path limit and no test name ends up in a parent folder.
- Quit cleanup leaves multiprocessing's resource tracker alone (no warning or KeyError at the end of a test run); tests no longer leave background workers or the iPhone Bonjour advertisement running.
- The iPhone server code and the Planning page script moved out of the largest files (`web_app_iphone.py`, `planning.js`).

## v0.7.30 — Read and listen, reviews before content, release identity, and timing safety

Range: [v0.7.29 → 0.7.30](https://github.com/TH1NKFASTER/pudge/compare/v0.7.29...0.7.30).

These notes are derived from the complete source diff against v0.7.29, including files that were still untracked in the development checkout before release. The database schema moves from v12 to v13; a backup is taken before migration.

### Light novels with audiobooks
- Added a "Read and listen" entry for light novels that have a paired audiobook. It opens the reader with the audio transport ready, Space plays and pauses, and the session is restored after an app restart.
- Paired reading offsets now come from one shared paired-audio clock in the reader and the sidebar, so the highlighted position and the audio no longer drift apart between the two.
- Improved text–audio alignment: every spoken character gets at least 80 ms of audio, so syllables no longer flash past after a slow stretch, and a sentence pause that speech recognition placed inside the previous clause is moved to the real silence. Existing alignments benefit without re-aligning.
- Fixed highlight problems: the reader's own auto-follow scroll no longer freezes the highlight, the word just finished is shown as finished, and changing the speed while paused keeps the highlight in place.
- Fixed audiobook playback: a confirmed seek survives late mpv clock updates, an immediate Stop and paused seeks into another file; the position is read consistently across file boundaries; mpv IPC replies are matched to their request.
- Added a drop overlay for adding EPUB/TXT files to the Light Novels page; other file types are rejected with a message.
- Reworked the Light Novel library into equal-height franchise tiles with a Continue button. A tile opens a side panel with all volumes; standalone multi-volume series keep the classic card. Panel covers are cached, so reopening it does not reload or flicker.
- Added direct Jiten deck binding for light novels by Jiten URL, ID or title search, without needing an AniList match. Jiten statistics appear on library cards once loaded.

### Sidebar companion and floating audiobook player
- Added a sidebar companion that shows due Jiten reviews between activities. Cards can appear every 1, 3, 5, 10 or 30 minutes or continuously; the next cards are prefetched and a review can be undone for 10 seconds. Loading, empty, error, interval and not-configured states are shown explicitly.
- Added a compact audiobook player to the sidebar while an audiobook is playing or paused: play/pause, ±15 s, previous/next chapter, scrubber, speed menu, bookmarks and Stop. When the audiobook is linked to a light novel, it shows the currently spoken text.
- Added an optional "Always on top" floating audiobook window. It is a non-activating macOS panel that follows you across Spaces and full-screen apps and can bring the main window back to the audiobook or to the linked light novel.
- The floating player hides itself while the light-novel reader for the same audiobook is open, without touching playback, and does not reappear on its own or on another Space after it was hidden or closed.
- Hovering a chapter on the main audiobook card highlights that chapter's range on the sidebar scrubber without moving playback.
- Clicking the sidebar audiobook cover opens the audiobook; the cover zooms with a pinch like other covers, and Jiten card images open the image viewer. The sidebar no longer rebuilds the light-novel text after alt-tab or while the window is hidden.

### Reviews before content
- Added an optional Jiten review step before each light-novel chapter and before each 20-page manga part, with separate settings. Each can require a fixed number of due cards (1–50) or every due word in that part.
- Review progress is saved per Jiten account and per version of the text. Content with no matching due words opens right away and is checked again on the next visit; changing accounts or content invalidates an open session.
- During read-and-listen with the light-novel review step enabled, crossing into a new chapter pauses the audio at the chapter start until the review is done. Moving playback to the sidebar or floating player dismisses the pending prompt.
- Words in the review step link to their Jiten page, loaded cards stay visible while the session is authorised, and a review that is still loading can always be cancelled.
- Preparing a review fails with a "retry" message when Jiten's parse or word states are incomplete or stale, instead of building a partial set of cards.

### Jiten and jpdb study cards
- Added a review-mode setting: all native grades (four for Jiten, five for jpdb) or two buttons, Fail / Pass. Grade keys can be reassigned per provider and mode, and the episode review step uses the same mode.
- jpdb now uses the grades from its official API, including native pass/fail; unsupported grades are rejected before sending.
- Added native jpdb parsing when jpdb is the study provider: words carry jpdb's own IDs and can be reviewed or added without a Jiten key. Parse results are cached per jpdb account, and a parse keeps the account it started with.
- Word colours follow the live card state from Jiten or jpdb. After a review the colour updates immediately, retrying briefly while Jiten still reports the old state, and the light-novel reader is recoloured as well.
- A deck is needed only to add a new word; due or known words review without a deck. Unavailable grades are greyed out with the reason on hover, and the chosen deck is remembered across app relaunches.
- Improved the card: the header row is vertically centred and wraps when there is no room, grades highlight on hover, jpdb's five grades get their own row, and Escape closes the card first even with text selected.
- Word details are cached per account and shared between readers, and the next eight cards are loaded ahead of time.

### Reading assistant and grammar
- Added "Explain grammar" to the translation popup in light novels, manga and visual novels, available before the translation finishes. Every grammar point is matched to an exact quote in the sentence and highlighted; points that cannot be matched are marked.
- Added a chat-style reading assistant panel: the grammar analysis is its first answer, follow-up questions continue the same context, the panel collapses to an edge tab (also with Escape), up to 100 messages are kept across restarts, Japanese in answers gets furigana and opens word cards, and answers can be copied.
- Added a separate reasoning level for the assistant (default: low), which makes grammar answers much faster.
- Fixed "Explain grammar" never sending a request and a pending answer clearing a newly typed question; the ✦ button in the light-novel reader opens and closes the assistant.

### Manga reader
- Added a Continue button to manga series cards; a series opens the same volumes side panel as light novels.
- Fixed progress saving: progress is committed locally only after the save succeeds, a failed save shows a message and is retried, and vertical strips save the most visible page.
- Pages beyond a part that has not been reviewed are no longer preloaded or shown, and far pages are unloaded in vertical mode.

### Deleting content in use, and menus
- Deleting a manga cancels its running OCR job and clears its review progress; a late OCR result can no longer recreate the book.
- In a bulk audiobook delete, a paused or failing audiobook no longer leaves a player running or loses its history. Deleting a light novel unlinks its audio review checkpoints, and deleting the same item again does nothing. Reading and watch history is kept when library content is removed.
- Dropdowns open on press: WebKit could drop the click, so menus such as the light-novel speed list sometimes ignored the first click. An open menu is no longer rebuilt under the pointer.

### Release discovery, numbering, and SeaDex
- Added a shared release-name parser built on Anitomy (`anitopy`). It never reads `12.5`, ranges such as `01-12` / `01 ~ 25`, NCOP/NCED/PV extras or SP specials as a regular episode, and it fills gaps such as `[03]`, `第03話` and `S1 - 01`. Without `anitopy` the previous parsers work unchanged.
- Added a local, rebuildable index of external anime IDs (AniList ↔ AniDB/MAL/TVDB/TMDB) from the Fribb and Anime-Lists mapping projects. It refreshes in the background at most once a day, validates each build and keeps the last good index if a download fails.
- Improved episode numbering: exact Anime-Lists rules apply piecewise before the relation-graph heuristic, later TVDB seasons count only with a season marker in the release name, S00 specials never become regular episodes, and when a rule and the AniList chain disagree nothing is imported.
- Fixed split-stage numbering (for example JoJo Steel Ball Run 2nd & 3rd STAGE): such an entry counts only its own storyline, and a release's episode identity is checked again just before the torrent is added.
- Added SeaDex (releases.moe) recommendations to interactive searches. Only an exact info-hash or Nyaa-ID match counts, "best" gets a larger bonus than "alternative", and SeaDex never makes a release trusted or bypasses auto-download filters. When SeaDex is unreachable, the last good snapshot is used.
- Improved quality upgrades: each search result stores a score-formula version and a hash of every scoring input, and an upgrade is considered only when both scores come from the same inputs.
- Fixed PLANNING titles followed while airing losing their final episodes when AniList switched them to FINISHED.
- A failing Nyaa mirror is skipped for five minutes while other mirrors answer, and an empty result from a fallback mirror is no longer treated as proof that a release doesn't exist.
- Tightened Nyaa title identity: a broadcast year identifies a TV season, named continuations stay separate entries, and partial matches no longer count.
- AniList related-media notifications and planned-release offers no longer include music videos; planned-release offers can be dismissed.

### Downloads, cleanup, and library repair
- Torrent removal is confirmed through the backend that owns the torrent before files are cleaned up or Pudge switches candidates. Interrupted candidate races are recovered through their recorded owner.
- aria2 treats a torrent as missing only when aria2 explicitly rejects that torrent; connection failures stay errors. Resuming an already-complete torrent no longer fails on an unchanged file selection.
- Download-leftover cleanup deletes a folder only with proof that Pudge made it; your own `.torrent` files, unknown folders and quarantine files are kept. Disk-limit cleanup no longer deletes files protected by an identity repair.
- Added `pudge repair-episode-identity` for existing misnumbered downloads: a read-only JSON plan for review, then `--apply-plan` after a database backup. `--migrate-history` relabels the file's single watch-history entry to the corrected episode.

### Subtitle timing and alignment safety
- Added a mandatory output check for every aligned subtitle. It rejects new 0 s clamps, new overlaps, order inversions, many lines collapsed onto one start and large scattered shift maps, while constant or piecewise shifts (cold opens, ad cuts) stay allowed. A broken result is never handed out; older cached outputs are rechecked before reuse.
- A large multi-block alignment map is no longer accepted on subtitle-activity overlap alone; without a confirmed edit boundary Pudge requires independent Japanese speech recognition, and rejects the subtitle when it is unavailable.
- Subtitles rejected by the output check, the embedded-reference discontinuity check or a content mismatch are no longer offered as automatic raw fallbacks. Manual `--sub` still works.
- Advanced timeline alignment: shared opening anchors resolve ambiguity in the subtitle-free opening, weak single-line endings contradicted by the reference are rejected, and short edits are searched for in the real source gap.
- Embedded reference tracks collapse only exact duplicate lines before alignment, and paired OP/ED music markers (`♪〜` / `〜♪`) stay on one clock supported by nearby dialogue.
- Speech verification that cannot finish retries a limited number of times; worker failures and timeouts are reported separately from speech recognition being unavailable.
- SRT output is written atomically, positioned ASS captions are converted with Pudge's own parser, and audio-activity analysis has a timeout so a stalled decoder cannot hang subtitle preparation.

### OP/ED detection and skipping
- Added local OP/ED detection for finished episodes on disk: audio fingerprints of each episode's opening and ending minutes are compared with neighbouring episodes, and a shared 30–180 s stretch is treated as the OP or ED. It runs as low-priority background maintenance and can be turned off with `[playback] intro_detection_enabled`.
- Added a "Skip opening/ending" button in mpv for detected segments. A click or the shortcut (`[shortcuts] mpv_skip_segment`, Tab by default) jumps to the exact end of the segment. Automatic skipping is opt-in (`[playback] auto_skip_intro` / `auto_skip_outro`), happens once per segment and never after you seek back. Skipped time never counts as watched time.

### Playback and mpv
- Added an "Explain current subtitle line" shortcut in mpv (`[shortcuts] mpv_explain_subtitle`, Ctrl+Shift+T by default). It sends the current line with context to the reading assistant in a panel that stays visible over fullscreen mpv; it is available only when an LLM is configured.
- Closing the mpv window, including with ⌘W, ends that playback session even when `input.conf` overrides the default close action, and helper processes started by the player are stopped.
- Playback saves carry a session and sequence number, so a retried save is never counted twice, and run through a lighter entry point.
- Subtitle prewarming during playback is limited to the next few lines, pauses while playback is paused or in Low Power Mode, and stops when the LLM is disabled.
- A ready notification for the next episode is no longer shown if that episode was already prepared when playback started.
- The video decoder in use is logged to help diagnose playback performance, and background-work scheduler races around lock release were fixed.

### App shell and macOS integration
- Rebuilt Cmd+Q shutdown: cleanup runs in the background while macOS waits, each step is logged, a 20-second watchdog stops leftover child processes, and running mpv launchers are detached so they can still save the final position.
- Clicking Pudge in the Dock or Finder always brings back the main window, including when it is minimised or a companion window is visible.
- Installing points old Dock pins at the current app bundle and removes hidden compatibility `.app` symlinks, so they no longer appear as extra Spotlight or Launchpad entries.
- Background workers (CLI, mpv, notification helper) no longer take on the GUI bundle identity, so they don't appear as extra Pudge icons in the Dock. Diagnostics list the running Pudge and mpv app instances.
- Assistant and "Read together" preferences are saved in the Pudge database and survive WebKit private storage and local port changes.
- The local HTTP endpoints require a per-session token, matching host and origin, a JSON content type and a bounded body size.

### Visual novels and screen capture
- Added capture through the macOS system window picker (ScreenCaptureKit). The picked window stays authorised for the whole session, and frames come from a live stream.
- The visual novel window list is cached and loaded in the background at startup.
- Capture failures record the error domain and code, the Screen Recording permission check and the requesting app; a failed capture closes its reading-time session, and cancelling the picker is not reported as an error.

### Settings, LLM, localization, and power
- URL, model and API key are remembered separately for Ollama and OpenAI-compatible servers; API keys are stored in Keychain and left out of backups.
- LLM calls request JSON output where needed and retry without it on servers that reject the option; a rejected reasoning-effort value steps down one level; every call logs status, token usage, finish reason and request id; empty, refused or non-JSON replies produce a specific error.
- Embedded-reference checks reject malformed LLM evidence instead of coercing it.
- The advanced Settings window and known backend errors are shown in English or Russian to match the UI language.
- Settings show the exact build and whether its files changed after packaging.
- Added settings for reviews before light-novel chapters and manga parts, the sidebar review interval, SeaDex, opening/ending detection and skipping, and their shortcuts. MangaOCR settings no longer offer an install-log button.
- Automatic power saving follows macOS Low Power Mode and reads the thermal state from macOS. Storage status refreshes at most every 30 seconds, UI state requests no longer re-check downloads and subtitles each time, polling runs off the UI thread, and a scheduled agent run exits immediately when no work is due.

### Backup, restore, and Companion sync
- Before a restore, Pudge stops the Companion server, waits for open requests, closes the light-novel services and drains in-flight database writes; services are rebuilt after a restore or rollback.
- Clearing a saved credential deletes it from Keychain. Diagnostic logs and bundles redact Companion pairing and access tokens.
- Mobile sync marks how far its history has been pruned and tells an older device to do a full reset. Pushed positions are checked against the current page count, chapter hash and length, and media duration.
- "Accept incoming" in a sync conflict is refused when progress changed since the conflict appeared or AniList already marks the episode completed.

### Installer, updater, and build identity
- `install.sh` restarts itself under zsh when started with bash or sh, and by default runs a short offline check (version agreement, compile, wheel). `PUDGE_INSTALL_FULL_TESTS=1` runs the full developer suite.
- The installer quits a running Pudge the normal way and waits up to 30 seconds; it refuses to replace the app while a session is still open.
- Each package records a build id and file fingerprints (`build-info.json`); the installer adds the install time, and the build is shown in Settings, the startup log and diagnostics.
- Self-update checks that background work is idle, asks the app to quit normally, refuses the update and reopens the old app if it has not exited, and removes downloaded update sources after 7 days.
- Release archives are named `x.y.z.zip`; a `pudge-macos-vX.Y.Z.zip` copy is still published for older updaters.
- Added `anitopy` as a dependency.

### Release tooling and repository
- Release and CI helpers moved from `scripts/` to `.github/release/`. The release workflow accepts `x.y.z` and `vX.Y.Z` tags and uses the bare version as the release title.
- Retired private research tools from the public repository: subtitle and manga OCR benchmark modules and CLIs, their Makefile targets, comparison scripts, internal docs and plans, and stray placeholder files. README and CONTRIBUTING were shortened.
- About 100 new test modules cover the changes above.

## v0.7.29 — Manga editing, review workflow, release discovery, and timing reliability

Range: [v0.7.28 → v0.7.29](https://github.com/TH1NKFASTER/pudge/compare/v0.7.28...v0.7.29).

These notes are derived from the complete source diff against v0.7.28, including new files that were still untracked in the development checkout before release preparation.

### Manga OCR, Mokuro, and manual correction tools
- Added adaptive multi-process Manga OCR. Worker count is bounded by observed free memory, falls back to one worker when memory information is unavailable, preserves completed pages when memory pressure interrupts a run, and shuts down coordinator/child process groups without leaving OCR workers behind.
- Added OCR benchmarking utilities for measuring real worker RSS and deciding when additional parallel workers are safe; benchmark runs are bounded by system-memory reserve checks and do not publish private OCR text.
- Added Mokuro import and an optional managed Mokuro OCR backend. Imports validate image identity and geometry in private staging before publication, preserve line-level coordinates, can discover an unambiguous nearby sidecar/archive, and do not overwrite a valid native Pudge OCR result.
- Added persistent manual Manga OCR editing: correct text, change reading order, edit region geometry/hitboxes, hide/restore regions, add regions, merge/unmerge regions, and split/unsplit regions. Manual layers survive restart and same-source OCR rebuilds, support undo/history, participate in study order, and fail closed when the source scan or region identity no longer matches.
- Added a corrections modal and direct reader controls for those edits, plus durable reader/status preferences and more detailed diagnostics for missing or unpainted study/status regions.
- Refined Manga/Jiten N+1 behavior: already-young Jiten words may provide context without becoming N+1 targets, large chapters use bounded sentence fallback, status/card-star eligibility is independent from the visual-highlight toggle, and imported Mokuro geometry is used without fabricating per-character boxes.

### Reviews and Jiten
- Added an optional “all due words from this episode” review-gate mode. Pudge resolves the episode’s prepared or embedded Japanese subtitles, intersects that vocabulary with the live Jiten due queue, requires every matching due card, introduces no new words, and permanently grants the episode after completion. An episode with no matching due words is granted immediately.
- Added native previous-review undo through Jiten, including an optimistic UI rollback, a previous-review strip, and Command-Z. Local gate progress is reversed only after the provider mutation is reconciled.
- Stabilized the review-card UI: the word stays in one slot when the answer is revealed, ruby/pitch information groups with the revealed word, closed and revealed cards reserve the same height, and `Show answer` occupies the same control row as `Again / Hard / Good / Easy`.
- Removed duplicate reading presentation for kana-only/single-ruby cards and tightened focus/hover transitions so the review overlay does not flicker or retain stale controls.
- Added explicit JitenMPV update controls: checking for an update is read-only, “up to date” and network failure are distinct states, and the official installer runs only after an explicit Update action.

### Anime releases, AniList, and personal schedules
- Added persistent discovery for anime that are still in AniList `PLANNING` when their first episode airs. Discovery waits for release metadata, retries with backoff, avoids retroactive old-release offers, survives restarts, and never treats a failed search as a successful transition.
- Added finished-anime sequel actions. Pudge can identify the earliest direct sequel, offer Planning/Watching depending on release state, and start a download for a released sequel without silently changing unrelated list status.
- Added AniList related-media notifications for newly added anime relations, with filtering/persistence so already-seen relations are not repeatedly surfaced.
- Improved absolute/release episode numbering across split cours and short stage entries, including safe local aliases for releases whose scene numbering continues across AniList entries. Nyaa matching now uses those aliases without letting them override unrelated season/title identity.
- Extended personal release schedules from weekly-only to validated hour/day/week intervals. Hour schedules use elapsed time, day/week schedules preserve wall-clock time across DST, edits carry a revision guard, and already-unlocked episode boundaries remain stable when a schedule is edited.
- Reduced anime-page/state startup work by avoiding repeated full-library reads while building ready-queue badges; state-build duration is now logged for regression diagnosis.

### Torrent state and download control
- Reworked the global torrent Off state around observed backend truth rather than requested intent. Unknown/read-failed backends are no longer displayed as confirmed zero traffic, stale polls cannot overwrite a newer toggle generation, and UI status is shared consistently across download surfaces.
- Added a cross-process admission gate so GUI, agent, audiobook, resume, reconnect, and delayed-start paths recheck the current torrent policy before starting network work. Switching Off waits for in-flight admission and blocks late starts from an older generation.
- qBittorrent Off handling now pauses both persisted and live Pudge-owned hashes (including audiobook jobs) while leaving foreign torrents alone, and continues attempting other hashes after an individual pause failure.
- aria2 read-only probes no longer auto-start the sidecar. Ownership detection and unreachable-sidecar recovery were tightened, while write paths explicitly ensure the backend is ready before duplicate probing/resume/search.
- Refined compact/download status copy and torrent-toggle geometry, including truthful confirmed-Off presentation without redundant secondary text.

### Subtitle selection and timeline alignment
- Advanced embedded-reference timeline alignment to `timeline-v6.19-edge-zones-audio-verify`. Start/end clock hints are now global only when they agree, remain valid as distinct master clocks for very large proven edits, and otherwise influence only their local edge zones instead of biasing the middle of an episode.
- Added guards for false late/tail clock jumps, transient non-monotonic excursions, and decreasing-clock transitions. Real large edits remain supported, while ambiguous short tails and unsupported jumps are rejected rather than guessed.
- Large opening edge disagreement can now require Japanese-audio verification even when subtitle cues fill the opening and there is no obvious long subtitle gap; older affected timeline-cache generations are selectively requeued.
- Improved Jimaku season parsing/ranking so explicit wrong-season files are rejected more strongly while valid roman/bare sequel naming remains usable.
- Playback subtitle cleanup preserves legitimate Japanese Han-only lines while still removing clear inline Chinese contamination.
- Replaced deprecated Pillow `Image.getdata()` usage in Manga OCR with a compatibility helper using `get_flattened_data()` on newer Pillow versions, removing the large warning flood from the test suite.

### Light novels, statistics, backup, and runtime recovery
- Added account-scoped Light Novel library snapshots for cold/offline startup. A failed AniList refresh no longer erases the last successful grouping, and local/manual AniList links are reconciled without overwriting conflicting explicit links.
- Made Statistics requests/mutations generation-aware and asynchronous so stale responses do not repaint over newer filters or corrections; exhausted journal pagination no longer keeps issuing requests.
- Backup restore now preserves destination-machine database/cache/library/media paths instead of importing absolute paths from the backup producer. The staged config is parsed by the real application loader before commit, and runtime rebind failure can roll back files/cache rather than leaving a half-restored installation.
- Hardened companion streaming/OCR lifecycle: active tickets and protected HLS files are retained correctly, invalid requests do not renew tickets, partial/truncated OCR batches remain retryable, and transcoders/jobs are cleaned up without publishing false success.
- Diagnostic log export now sanitizes sensitive text before packaging.

### UI, installation, and release engineering
- Flattened advanced settings so power-saving and review-gate controls are first-class sections instead of being hidden behind an “Additional settings” wrapper; select enhancement and click-away/Escape ownership were tightened.
- Updated the macOS application icon/padding and made installation use the same canonical icon asset.
- Replaced the old root-level generic brand migration scripts with the scoped `pudge/legacy_install.py` migration used by installation.
- Expanded the release source bundle to include documented developer paths (`tests`, `docs`, `scripts`, `Makefile`, protocol docs, and workflow fixtures) and added a bundle validator for required files and local Markdown links.
- Added the same quality gate to GitHub release CI that runs locally before the four test batches, and hardened release staging so unrelated dirty files are not accidentally included in a normal release metadata commit.
- GitHub Release bodies are now sourced from the matching `CHANGELOG.md` version section. Re-running a release workflow also refreshes the existing Release body, fixing the behavior that left v0.7.28 with only GitHub’s generated “Full Changelog” link.


## v0.7.28 — Statistics, study workflow, library scheduling, and Manga OCR

Range: [v0.7.27 → v0.7.28](https://github.com/TH1NKFASTER/pudge/compare/v0.7.27...v0.7.28).

These notes describe the source changes relative to v0.7.27. They do not imply that every feature has been validated on a release build.

### Statistics and cross-device history
- Added a Statistics page with overview, per-work summaries, an activity calendar, and a journal. Filter by period, content type, or work; edit recorded activity, add manual entries, export CSV, and reset statistics history.
- Introduced an append-only consumption ledger with stable media identities, sessions, activity events, correction records, and device-scoped event sequencing. Anime, manga, light novels, audiobooks, and visual novels contribute supported activity observations.
- Report elapsed active time with overlap-aware aggregation; distinguish first-time and repeat consumption where native volume data is available. Manga page counts and light-novel text ranges are recorded separately from time. Native volume coverage begins when tracking is enabled; historical progress is not represented as measured consumption.
- Extended mobile synchronization to replay consumption records alongside the existing progress protocol, including conflict detection and history-reset epochs.

### Reading and review
- Added an optional per-episode review gate for playback, with configurable review count, a dedicated review-card overlay, progress persisted per account and episode, and prefetching of existing Jiten review cards. It is disabled by default.
- Require evidence of an existing reviewable card before strict-gate submission; never silently count or retry a review whose remote outcome is unknown. JPDB capability discovery is present, but strict playback gating is not enabled for JPDB because the required review-enumeration and reconciliation guarantees are unproven.
- Refresh Jiten card/deck state independently of cached text parsing, prefetch state for the parsed local corpus, and offer optional highlighting of eligible N+1 words in the readers.
- When reviewing a word absent from the selected Jiten study decks, support adding it to the selected deck with a contextual sentence; manga study can also attach the source page. Revalidate membership before mutation to avoid duplicate additions.
- Improved reader text and ruby interactions, study-card context selection, and recovery of chapter images/covers.

### Library, playback, and personal scheduling
- Group related manga and light-novel series into franchise shelves with expand/collapse and preserved scroll position. Improve local cover previews, including source resolution and retry behavior.
- Added personal weekly episode-release schedules with explicit time zones and rewatch support. Future episodes stay locked until their scheduled release; notifications and retention respect the personal schedule.
- Adjusted playback admission, session tracking, and UI presentation for the review gate and personal schedule.

### Power and background performance
- Added manual energy-saving mode and automatic low-battery policy with hysteresis. Background work reports its reason for waiting and cooperates with the policy.
- Reduced redundant refresh/poll activity, refined task admission/retirement, and improved runtime diagnostics around application sessions and background work.

### Manga OCR and quality tools
- Extended layout-aware OCR recovery for short/partial columns, missed main text alongside ruby, trailing glyphs, punctuation, bold or stylized text, and large sound effects. Added bounded cross-candidate consensus and geometry/artwork guards to limit invented text, duplicate regions, and unintended merges.
- Improved word/ruby hitboxes and reader integration. Added regression tests for missing characters, short text near furigana, and text-region boundary recovery.
- Added benchmarking tools and documentation for JMangaBench and Manga109, a review-diff utility, and a 40-page One Piece golden-text test corpus with comparison tooling. Review the golden-data licensing and redistribution scope before publishing it in a public repository.

### Tests and release preparation
- Expanded unit, integration, and regression coverage across OCR, the study workflow, scheduling, statistics, synchronization, energy policy, and reader UI. Added benchmark Makefile targets and improved test-batch handling.
- This is a source-diff summary, not a test-pass report; complete local and macOS release validation must be run separately.

## v0.7.27 — Manga OCR, runtime hardening, and more accurate synchronization

Range: [v0.7.26 → v0.7.27](https://github.com/TH1NKFASTER/pudge/compare/v0.7.26...v0.7.27).

This changelog is derived from the actual Git diff against tag `v0.7.26`, not from chat memory.

### Manga OCR and text geometry
- Significantly expanded layout-aware OCR with candidates from binary components, vertical-line structure, raw layout, and dark text blocks, merged with OCR output.
- Vertical columns and complex text blocks now use stripe geometry, gaps, expected glyph counts, kinsoku boundaries, and neighboring layout candidates instead of treating one OCR rectangle as one line.
- Added multiple recovery stages for missed text: raw-gap augmentation, contextual recall, post-cluster recall, and bounded local consensus for weak regions.
- Tightened filters for ruby/noise/art regions, duplicate text, and accidental merges between neighboring columns, including dedicated handling for small kana, punctuation, wide/cropped SFX, and short dark rectangles.
- Apple Vision now exposes range-level geometry. Segments marked `accurate-range-boxes-v2` use actual character bounds instead of evenly splitting the whole OCR box.
- The OCR artifact moved to schema `pudge-manga-ocr-v3` with explicit status and geometry-source metadata; old v1/v2 artifacts are upgraded when read.
- Repeated Latin page headings can be repaired by cross-page consensus while preserving existing segment geometry rather than inventing glyph boxes.
- The region-cache key moved to `v59-layout-token-geometry` so incompatible older results are not reused as current output.

### Manga runtime and reader
- Volume OCR now has generation/revision ownership plus a source fingerprint, preventing stale workers from publishing after rebuilds, source replacement, or a newer OCR generation.
- Page status, region cache, and OCR artifacts are written atomically and incrementally; a completed page can be published without unsafe whole-state rewrites.
- Added explicit volume OCR progress/state, including current page, prepared/processed pages, failures, and yielding to higher-priority interactive work.
- Merely opening a volume no longer has to start full-volume batch OCR. Dedicated `OCR volume` / `Rebuild OCR` actions control full processing.
- The currently visible page can receive foreground OCR without waiting for the background volume pass; background OCR yields through the shared scheduler.
- The reader now has a selectable text layer. Word hitboxes come from OCR segments and accurate geometry, while text selection and whole-bubble selection are separate from study-card clicks.
- Added region/word/hitbox debug overlays plus `scripts/replay_manga_surface_map.js` for replaying surface maps without reproducing the whole reader session manually.
- Added quick page selection, improved cursor/viewport anchoring during zoom, and stabilized page virtualization.
- `Reset reading progress` resets the reading position without deleting AniList linkage or library metadata and is available for both individual volumes and series.

### Subtitles and timeline alignment
- Timeline alignment now handles weak false opening excursions: a short clock outlier can be removed when stronger clocks on both sides and independent long-gap evidence agree.
- After that repair, the transition between the two clocks can be anchored inside the proven opening gap so monotonic repair cannot drag the post-OP offset backward through real dialogue.
- Added a narrow holdout-based recenter for the pre-OP plateau: high-quality independent windows may select the neighboring whole-second clock while leaving a stable post-OP plateau untouched.
- Expanded the embedded opening scaffold for cases where a large gap-supported ALASS transition collapses the opening gap; the relative ALASS clock is now handled separately from local refinement.
- Added more guards against degrading a strong embedded timeline and richer diagnostics for opening-clock recovery and rejection decisions.
- The timeline algorithm key is now `timeline-v6.14-opening-preclock-holdout`, so older cached timing results are not treated as equivalent.
- Subtitle jobs gained `generation` and `owner_token`; defer/reset/postpone/ready/delete operations and state publication can be bound to the owning attempt.
- A stale worker after Fresh/rebuild or a new claim can no longer overwrite the state of the newer attempt; the manager validates ownership before publishing results.
- Cross-path subtitle-history recovery now requires a sampled content fingerprint of the video. Legacy history without a fingerprint is accepted only for the exact original path.
- Manual Fresh is scheduled as priority user work and can preempt/yield heavy background OCR.

### Visual Novel reader
- macOS selected-window capture now uses explicit ScreenCaptureKit (`SCShareableContent` / `SCScreenshotManager`) instead of desktop-capture behavior.
- Real ScreenCaptureKit errors are authoritative for permission/backend state; a false TCC preflight result alone no longer blocks capture attempts.
- Added configurable dialogue ROI plus a separate speaker region above it, with several ready-made dialogue-area presets in the UI.
- OCR scores the dialogue ROI first and uses a bounded full-frame fallback only when it produces better text; speaker OCR runs separately and only with sufficient contrast.
- Frame fingerprints are computed over the working ROIs, reducing unnecessary full OCR on unchanged frames while still allowing retries after empty results.
- Capture/session generation prevents late callbacks from an old run from mutating the current transcript/UI; vanished windows and permission/backend failures receive distinct recovery codes/actions.
- Asynchronous text parsing in the web UI is also bound to the current render/session generation so stale responses cannot replace newer dialogue.

### Light Novels and audiobooks
- Jiten parsing is single-flight by text hash: identical concurrent requests share one execution and result/cache entry.
- Parse admission limits concurrency, prioritizes interactive reading over background parsing, and spaces requests over time.
- Light Novel SQLite access gained an explicit context-managed connection lifecycle with commit/rollback/close while keeping raw `_connect()` compatibility for existing callers.
- Paired-reading alignment now removes short rejoining local-rate outliers when they imply unrealistic local speed and then return to the established clock.
- Audiobook playback gained a unique session identity and per-run IPC socket. A stale monitor can no longer stop playback, delete the socket, or persist position for a newer session.
- Audiobook-service `close()` tracks worker threads/processes, cancels background work, and reports workers that fail to terminate instead of silently exiting.
- LN↔audiobook alignment generation now has generation/cancellation ownership and unique temporary outputs, preventing stale attempts from publishing after a newer run or cancellation.

### State, backups, shutdown, and downloads
- Backup restore now fully extracts and validates into staging first, including SQLite integrity checks, before committing live files.
- Rollback copies of the database, config, and restored cache files are created before replacement; commit failures restore them.
- During restore, the web runtime stops owned OCR/audiobook/supervisor work, blocks conflicting maintenance threads, and recreates runtime services after commit or rollback.
- `TaskSupervisor` gained suspend/resume/quiesce/shutdown with waiting for owned tasks/processes; clean shutdown is not reported while owned work remains alive.
- Download intents now use atomic read-modify-write mutation with revision semantics so late completion from an older generation cannot close a newer intent.
- Added shared `process_utils.pid_alive` to avoid divergent PID-liveness logic across subsystems.
- Disabling global torrent traffic now presents unfinished downloads as paused; re-enabling first resumes existing backend jobs instead of requiring a new torrent.
- Home/compact status distinguishes paused downloads from active traffic, so ETA/status no longer imply progress while torrent traffic is disabled.
- Full application shutdown waits for manga OCR, audiobook workers, and TaskSupervisor. Red close/Cmd+W still hides the window, while detached playback can continue independently of the GUI process session.

### Test runner and CI
- Reworked the batch runner so every test file executes in an isolated subprocess with its own `PUDGE_HOME`, temp directory, and pytest basetemp.
- A failing file no longer hides results from later files in the batch; stdout/stderr, JUnit, runtime log, and JSON summary are retained per test file.
- Added per-file timeouts and machine-readable totals for passed/failed/skipped/xfail/errors/timeouts.
- Batch-result fingerprints now include source/test-tree contents, dependency versions, Git commit, and tracked working-tree state, preventing result reuse across different implementations.
- CI always uploads batch-result artifacts, and the Makefile creates distinct result directories for parallel batches.
- The diff adds a large regression suite for Manga OCR/geometry, subtitle timing, lifecycle ownership, backup restore, torrent state, LN/audio alignment, and Visual Novel capture. The presence of tests in the diff is not a claim that they passed on a particular machine.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.26...v0.7.27).


## v0.7.26 — Durable subtitles, audiobooks, and paired-reading accuracy

Range: [v0.7.25 → v0.7.26](https://github.com/TH1NKFASTER/pudge/compare/v0.7.25...v0.7.26). Status: published GitHub Release.

### Ready state and subtitle queue
- Accepted prepared text subtitles are persisted in a managed durable directory outside disposable macOS caches; existing valid files migrate into the new storage.
- Refresh and integrity checks detect missing selected-subtitle files, clear false Ready state, and start recovery. History is used only when a usable prepared result still exists.
- Losing a previously accepted result forces a full rebuild even when the candidate set is unchanged; legacy records without the new force-processing marker can still recover.
- The queue prefers each title’s next unwatched or first blocking episode rather than later episodes with a higher internal priority.
- A later downloaded episode no longer hides a problem on the nearest unwatched episode in Ready/Completed. Heavy work waits for active playback and resumes afterward.
- Duplicate completed torrent records no longer repeatedly register the same local video and create endless subtitle jobs.
- Added a per-title setting for requiring Japanese subtitles without deleting already present files. Resetting progress no longer automatically moves a new/planned title into Watching.

### Synchronization and sources
- Expanded episode-start refinement, sparse pre-OP lines, and post-OP timing reacquisition using agreement between STT text, acoustic onsets, and the embedded track.
- Strong embedded timelines are protected from degrading STT results; weak isolated late transitions and unsupported edge jumps are suppressed.
- Real simultaneous cues are preserved when preparing playback SRTs; touching sequential cues still account for mpv rendering behavior.
- Added a narrow correction for the known incomplete Nanako source for Bleach S01E45. It requires exact identity and a verified embedded-reference structure; this is source-specific repair, not general missing-text generation.
- Improved episode-number recognition in BDSUP archives and recovery of prepared results from Jimaku history.
- STT selects Japanese audio and rejects ambiguous dual-audio; caches depend less on filesystem location for identical content. Added MLX memory limits and transient-error handling.
- Nyaa search gained stricter season, related-title, title-plausibility, and size checks, plus broader proxy handling and torrent-file metadata retrieval.

### LN and paired listening
- Reworked chapter-start recovery using spoken chapter number/title, introductory boilerplate, weak early anchors, and regions where narration has not yet reached the main text.
- Added precise local chapter-onset recognition, readings from parsed text, and phonetic anchors. When precise evidence is insufficient, bounded transitions across Japanese reading units are used.
- Fixed highlight movement while paused, recovery after start/seek, premature highlighting of opening words, and jumps in sparse regions.
- Reworked runtime position indices and active-fragment scrolling; refinement parsing can update alignment without repeating compatible work from scratch.
- Furigana and word cards now cooperate with paired reading, vertical mode, and native selection. Text without a Jiten result gets a generic fallback card and reading interpolation.
- EPUB import better handles tables of contents, fragment links, repeated headings, technical sections, and image pages, including ttsu-like markup.
- Images no longer add false textual length to the audio scale. Added inline rendering, blur, and opening images without unintentionally changing reading position.
- Refined Read up to here, Play from here, card sizing/re-closing, search, Escape behavior, selection, and bulk library actions.

### Audiobook library and downloads
- Audiobooks are grouped by series and volume with Volume N labels; added series/volume selection for bulk deletion and display of the nearest unfinished volumes.
- Collection import distinguishes volume, disc, and chapter directories and no longer lets a nested chapter number replace the volume number.
- Added audiobook search for LN, including works inside compilation Nyaa torrents; file selection uses series path and volume number.
- Selective volume downloads support qBittorrent and aria2. Selection manifests allow import recovery after restart and prevent linking a volume to the wrong series.
- Search and download views use local information first and enrich it with network metadata afterward. Cover and audio-file metadata extraction runs in the background.
- Audiobook STT is now a queued process with partial checkpoints and reuse of completed fragments; stale workers and leftover audio players are cleaned up.

### Audiobook generation and LLM
- Added optional audiobook generation from LN using managed Irodori-TTS or a configured compatible service, including Irodori install/check support and logs.
- Long chapters are split into bounded requests and parts are merged; progress is based on processed text and persisted in a manifest.
- Added pause, resume, cancel, and regenerate actions while preserving visible failed state for retry.
- Added speaker annotation and character voices with stable profiles by series and AniList character identity.
- Annotation can be exported as an archive across local series volumes and imported back without requiring an LLM; source-text hashes prevent applying annotations to changed chapters.
- The LLM client gained OpenAI-compatible API support, configurable reasoning effort, incompatible-parameter handling, and clearer provider errors.
- Added explicit Jiten data refresh and preparation of chapters not yet parsed.

### Download control and installation
- The global torrent toggle is synchronized through protected config writes, with optimistic UI confirmation and a fallback local HTTP control path.
- Recovery of damaged/orphaned downloads clears completed intents before reselection; disabled torrent traffic leaves jobs waiting instead of downloading immediately.
- Empty tasks for already watched and deleted media are removed while unconfirmed unwatched jobs are preserved.
- Installation from current sources supports Git worktrees and explicit `PUDGE_BUILD_CURRENT_TREE`; stale `build/lib` output is isolated during builds.
- The package is installed without leftovers from the previous version and then byte-compared against the wheel, exposing stale runtime files even when the version number is unchanged.
- Backups include the new durable prepared-subtitle directory; Apple Vision OCR uses a scoped autorelease pool.

### Verification tools
- Added a subtitle benchmark CLI and corpus using an embedded Japanese track as ground truth, with timing-error metrics, segment reports, and replay of saved cases.
- Added scripts for algorithm comparison and ten levels of STT influence with checkpoints, partial results, and exported comparisons.
- Stress/benchmark media is isolated from normal library scanning; source-identity and previously acquired-case recovery checks were expanded.
- Updated documentation and many regression tests. The presence of these tests in the diff is not a claim that they were executed successfully while preparing this changelog.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.25...v0.7.26) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/744e8b3f0c8ebb9bf738fbe9af69b87bfd58460f).


## v0.7.25 — Window lifecycle, durable Ready state, and OCR memory

Range: [v0.7.24 → v0.7.25](https://github.com/TH1NKFASTER/pudge/compare/v0.7.24...v0.7.25). Status: published GitHub Release.

### macOS and interface
- The red close button and Cmd+W hide the window while keeping the session alive; reopening from the Dock restores it, while Cmd+Q remains a full quit.
- Added a macOS delegate proxy for termination/reopen behavior and fixed a PyObjC crash path when closing the window.
- Initial Home refresh now combines AniList synchronization and maintenance, reducing intermediate card jumps between sections.
- Refined Planning, global search, Cmd+F, local-media highlighting rules, and readiness labels.

### Subtitles and OCR
- Background subtitle upgrades preserve an already confirmed Ready state; added recovery for records downgraded by stale upgrade jobs.
- Prepared bitmap OCR can be used for playback but counts as Ready only when the `ocr_counts_as_ready` policy allows it.
- PGS/SUP decoding now streams compositions instead of keeping all images in memory.
- Added OCR-worker RSS monitoring and diagnostic progress; heavy library scanning is coordinated with OCR through the scheduler.
- Added persistent Jimaku unpack manifests and reuse of bitmap/OCR outputs, reducing repeated unpacking, synchronization, and recognition.

### Library, audio, and resources
- Added a fingerprint cache for library scans so unchanged roots do not require another full traversal. Removed duplicate scanning during one manual Refresh.
- Improved recovery of aria2 `paused 0/0` records and episode ownership checks so stale rows do not assign a neighboring episode’s file.
- Audiobook bookmarks gained rename, reorder, and post-deletion restoration; source actions and cover preview were added.
- CPU/RSS diagnostics are split by process role and include 5-, 15-, and 60-minute summaries.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.24...v0.7.25) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/58bda4bfd565703be7777bc3a04cb64707578a9a).


## v0.7.24 — Unified search and series-level libraries

Range: [v0.7.23 → v0.7.24](https://github.com/TH1NKFASTER/pudge/compare/v0.7.23...v0.7.24). Status: published GitHub Release.

### Search and Home
- Added global search across local media with normalized titles and AniList aliases, plus recently viewed history.
- Sidebar context actions can search for new subtitles/releases, refresh AniList, and scan local files.
- Managed local episodes are reconciled with already reached AniList progress so watched content does not remain Ready.

### Manga and LN
- Libraries were reworked around series/volume selection, context actions, Jiten metadata, and AniList ratings.
- Added recursive manga-image import with folder grouping, normalized volume numbers, and nested Manga-Zip layout handling.
- Improved physical spread handling and preservation of original page names for later imports.
- Page loading/prefetching is separate from marking content read: forward progress updates reading progress and the last displayed page completes the volume.
- Tooltips show read pages out of the total; library redraw and series scrolling were stabilized.
- LN/Manga selection is cleared when leaving the section; LN preparation always covers the current and next chapter.

### Synchronization and diagnostics
- Extended pre-OP timing-gap refinement using embedded lines while preserving the stable main portion of the episode.
- Low-frequency macOS energy diagnostics now enable automatically with a 30-second sampling interval.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.23...v0.7.24) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/4276286dcdef1f81af6d3de499e46448bfa8fcb7).


## v0.7.23 — Progress reconciliation, Safe Mode, and technical stabilization

Range: [v0.7.22 → v0.7.23](https://github.com/TH1NKFASTER/pudge/compare/v0.7.22...v0.7.23). Status: published GitHub Release.

### Progress and playback
- Ready and Continue Watching are reconciled with AniList progress so episodes already watched on another device do not reappear as next on the Mac or companion.
- Stale mobile progress cannot un-complete an episode; the companion refreshes the library when returning to the foreground.
- Added viewing/resolving mobile-sync conflicts, bounded event history, and revoking a device’s stream access.
- Compatible companion video may be served without transcoding; streaming-cache cleanup and reuse were improved.
- Fixed LN highlight position after ±5s and ±15s seeks.

### Sources and recovery
- Jimaku search now considers exact AniList/title matches beyond the first four entries when duplicates hide the desired source.
- Added Safe Mode after abnormal termination, with database diagnostics and backup access; a planned update is not treated as a crash.
- Safe Mode disables download monitoring and subtitle preparation and offers restart into normal mode.
- Added a two-stage uninstaller that computes Pudge-owned paths. External media folders and third-party applications are excluded from its plan.

### Data and internal services
- Added shared identity, diagnostics, cache-artifact accounting, and background task/process control services; Job Center checkpoints were expanded.
- A backup is created before database migration, and migration/data-link execution was reworked.
- Supported secrets can now be stored in macOS Keychain for standard user configuration. Environment variables retain priority; configuration fallback remains when storage is unavailable.
- Added secret masking in UI and diagnostic cleanup, versioned state snapshots, and dedicated controllers for several web operations.
- The scheduler considers resource, power, and thermal constraints; failure of an auxiliary resource probe must not stop core work.
- Added a dependency lockfile, release-metadata/config-example consistency checks, property/performance tests, and torrent-history analysis tools.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.22...v0.7.23) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/d5fb1c3907f39a7a917ada1a8fec550dea912df8).


## v0.7.22 — Recovering ready subtitles without requiring ffmpeg

Range: [v0.7.21 → v0.7.22](https://github.com/TH1NKFASTER/pudge/compare/v0.7.21...v0.7.22). Status: published GitHub Release.

### Companion
- Recovering an already existing SRT/VTT no longer requires ffmpeg merely to resolve its source.
- When conversion or extraction is actually needed, Pudge uses the discovered or configured ffmpeg path; those operations still require a converter.

### Development
- The Makefile now prefers `.venv-test/bin/python` when available and otherwise falls back to `python3`.
- Updated release-command and runtime-recovery checks along with version metadata.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.21...v0.7.22) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/de0d9d2fc4e718b3b36091f230d08df8c2286e4f).


## v0.7.21 — Browser companion and anime playback

Range: [v0.7.20 → v0.7.21](https://github.com/TH1NKFASTER/pudge/compare/v0.7.20...v0.7.21). Status: tag without a published GitHub Release.

### Companion
- Added an installable browser companion UI: landing page, manifest, service worker, and resources packaged with the app.
- The library groups content by series and can open LN, manga pages, and audiobooks, including covers and a hidden-image placeholder.
- Added enabling the local server from settings, LAN-address discovery, and access management for connected devices.
- Anime is served as HLS with ffmpeg preparation, job state, caching, and temporary access tickets for segments.
- Subtitles are converted to WebVTT; the web player gained text interaction and local progress exchange.

### Recovery and release
- Added a shared subtitle resolver that checks the current path, selection history, and embedded tracks when recovering playback.
- Refined subtitle path/permission handling and runtime-state reset.
- Added a release-preparation script that validates version, Git state, and tags; release and mobile-protocol documentation was updated.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.20...v0.7.21) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/a3e652c7e30e8036f40ff406cc7e34af95a9c72f).


## v0.7.20 — Media libraries, LN highlighting, and the mobile-sync foundation

Range: [v0.7.19 → v0.7.20](https://github.com/TH1NKFASTER/pudge/compare/v0.7.19...v0.7.20). Status: published GitHub Release.

### Import and library
- Added shared drag-and-drop import and watching of configured media folders with source-change detection.
- Removed LN sources are remembered so automatic scans do not immediately re-add them. Batch actions, series deletion, and library-view restoration were expanded.
- LN covers moved from large inline fields to file-backed storage, with migration and lighter card queries.
- Improved Japanese LN-source detection, background AniList linking, and Jiten data retrieval for series and individual volumes.
- Anime gained additional Shana/SubsPlease search sources and local release history; completed-download reconciliation with real files was improved.

### LN and audiobooks
- Reworked the highlight scale so dense text anchors, Japanese reading-unit weights, punctuation, and speech pauses all contribute to position.
- Added alignment quality reports, reprocessing, and paired-reading trace export.
- Pause, stop, and time jumps are faster; audio control is coordinated between library and reader, while audiobooks use isolated mpv control.
- Fixed multi-file audiobook transitions, position restoration, word skipping after seek, and seek-arrow behavior.
- Refined furigana toggling, reserved layout space, and the point at which furigana hides during listening.

### Manga and subtitles
- Added a versioned manga OCR artifact containing normalized pages, regions, and geometry; incompatible old cache results are cleared.
- Expanded direct text overlays, vertical-text detection, text selection, and Jiten-card opening. OCR diagnostics can export backend/frontend geometry.
- Subtitle priority now accounts for language in both content and filename; removal of Chinese lines from bilingual CJK subtitles was improved.
- Refined post-OP shift reacquisition and protected strong embedded timelines from contradictory speech results.

### Mobile sync and resources
- Added the companion server foundation: pairing, device tokens, access revocation, library snapshots, a change journal, and progress exchange for anime, manga, LN, and audiobooks.
- Added the protocol HTTP server and paired-reading link storage. The full browser companion arrives in the next tag.
- Improved global torrent-traffic control, managed aria2 shutdown, and coordination between the background agent and the active app session.
- Added cleanup for temporary audio cache and diagnostic logs, refreshed selection controls, and runtime-diagnostic export.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.19...v0.7.20) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/1b51114b43403d93229570fea0d63f0941545fff).


## v0.7.19 — Pudge dialogs and JitenMPV permissions

Range: [v0.7.18 → v0.7.19](https://github.com/TH1NKFASTER/pudge/compare/v0.7.18...v0.7.19). Status: published GitHub Release.

### Interface
- Hovering an audiobook chapter highlights its range on the timeline.
- Added an asynchronous branded confirmation dialog with the Pudge logo; native `confirm` calls were replaced in the web UI.
- Native Cocoa dialogs now use the Pudge icon; the pywebview requirement was updated.

### JitenMPV on macOS
- Onboarding and settings now explain the Developer Tools permissions required for Pudge and mpv.
- The app can open the relevant System Settings pane, and completing the step is persisted in configuration.
- Starting playback without confirmed permission records a clear diagnostic warning.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.18...v0.7.19) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/9cb579be83b10cb69065ff94d3176daf8c534107).


## v0.7.18 — Unified states, heavy-work coordination, and episode-start protection

Range: [v0.7.17 → v0.7.18](https://github.com/TH1NKFASTER/pudge/compare/v0.7.17...v0.7.18). Status: tag without a published GitHub Release.

### Architecture and downloads
- Seasonal/absolute episode-number resolution moved into `episode_numbering.py` and is shared by the CLI, manager, and UI.
- Episode-card state now comes from the shared `presentation_state` layer; a ready local file should not be hidden by stale transport state.
- Added a download-intent journal recording candidate, backend, selection progress, and winner. aria2 candidate switching and queue-priority control were expanded.
- Destructive switching to another release is restricted once downloaded bytes exist.
- Added a shared heavy-work scheduler with interprocess locking. New OCR/STT/alignment jobs wait for resources and for priority playback to finish.

### Subtitles
- Ambiguous large episode-start corrections are sent to Japanese-speech verification; stable timelines retain the fast path.
- Added limits for dangerous ALASS/STT maps, especially when multiple large jumps could move dialogue into the OP.
- Opening lines are matched to STT sequentially so one speech segment cannot be reused for multiple cues.
- Pre/post-OP refinement is reconciled with the embedded reference; added idempotence, order, duration, shift-invariance, and noise-stability checks.
- Rechecking for improved subtitles uses increasing backoff after completed checks.

### LN, settings, and release
- LN progress is based on character count rather than chapter fraction; the tooltip shows exact values.
- Paired-reading highlighting no longer pre-highlights the next word while paused. Default styling and selected-theme persistence were refined.
- Policy/playback settings were simplified and unavailable controls now explain why. MangaOCR is included in initial dependency installation.
- Release builds export dependencies through uv with hashes; Python and JavaScript syntax checks were expanded across app sources and scripts.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.17...v0.7.18) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/04a0cfc373ffa32673b64b8ec058ff01ba5fb35f).


## v0.7.17 — Removing stale downloads and numbering through AniList relations

Range: [v0.7.16 → v0.7.17](https://github.com/TH1NKFASTER/pudge/compare/v0.7.16...v0.7.17). Status: published GitHub Release.

### aria2 and Home
- Empty recovery magnet helper jobs are removed when the exact video file for that download already exists locally. Without a confirmed file, the helper job is preserved.
- Metadata-only recovery prefers magnets with a more complete tracker set; zero-size jobs participate in stall detection.
- Seed-only jobs no longer consume active-download slots. Removing stale legacy info-hash entries tolerates a missing job but does not hide real client errors.
- A locally ready episode takes precedence over stale transport state on Home; states that require enabling OCR survive intermediate refreshes.
- Compact cards keep percentage and ETA while detailed network metrics move to the download center.

### Subtitles and AniList
- The final path returned by subtitle preparation is treated as the authoritative selection result.
- Absolute-numbering offsets now use the complete cached franchise graph, including intermediate OVA/bridge entries. Stale partial estimates can be refreshed.
- The internal minimum release-selection score is hidden from user settings.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.16...v0.7.17) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/8c944758d0e0bc6b9a617da0b2abcd2fbade5716).


## v0.7.16 — Torrent backend control and translation in mpv

Range: [v0.7.15 → v0.7.16](https://github.com/TH1NKFASTER/pudge/compare/v0.7.15...v0.7.16). Status: published GitHub Release.

### Downloads
- qBittorrent and aria2 are handled concurrently: actions route to the owning backend and global torrent-traffic control was added.
- Added manual and automatic recovery for aria2 downloads with no live peers while preserving verified partial data.
- aria2 verification state is separate from file readiness. Stall recovery uses a 15-minute progress window and 30-minute cooldown.
- Base32 magnet hashes are normalized to hex; large torrent-metadata addition, newly added job discovery, and control-file recovery were improved.
- Incomplete torrent videos are excluded from heavy processing; deterministic subtitle-validation failures receive a longer retry delay.

### Subtitles and mpv
- Large local episode-start corrections can apply only before the OP without shifting an already stable main timeline; affected cached results are queued for rebuild.
- Exact Jimaku candidates may be accepted when independent Japanese sources agree on one clock and the embedded English reference is noisy.
- Added translation of the currently visible line inside mpv with up to 16 previous Japanese lines as context; the English track is additional context.
- Added low-priority translation-cache warming during playback and removed the previous separate subtitle-study window.

### Initial setup and reading
- Added dependency checks and guided initial setup for media and language-study tools.
- Added mutually exclusive JitenMPV / jpdb-mpv-plugin selection; jpdb-plugin discovery covers standard mpv directories and versioned installs.
- Anime Debug can be opened for a specific episode of a multi-episode title.
- Expanded LN bookmark saving and position reset; test logs are separated from runtime logs.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.15...v0.7.16) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/1d3063d7c71fafcfcefd5674525100f659e9df7e).


## v0.7.15 — Maintenance release after the PID fix

Range: [v0.7.14 → v0.7.15](https://github.com/TH1NKFASTER/pudge/compare/v0.7.14...v0.7.15). Status: published GitHub Release.

### Release contents
- Updated package version, README, and CHANGELOG entry to validate the preceding updater fix.
- Application code and tests are unchanged from v0.7.14.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.14...v0.7.15) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/e3c8bb7c689ed1ef3dc77709ebe437280a0ce940).


## v0.7.14 — Stopping the exact PID during updates

Range: [v0.7.13 → v0.7.14](https://github.com/TH1NKFASTER/pudge/compare/v0.7.13...v0.7.14). Status: published GitHub Release.

### Fix
- The updater receives the PID of the exact process that initiated the update via `os.getpid()`.
- Shutdown and follow-up verification use that PID instead of broad command-line process matching.
- If the original process survives, the updater reports its PID and aborts installation. Lifecycle tests were updated.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.13...v0.7.14) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/02e0d94d390f6d05f4ee6a8cf86491a4674c65ed).


## v0.7.13 — Maintenance release for update verification

Range: [v0.7.12 → v0.7.13](https://github.com/TH1NKFASTER/pudge/compare/v0.7.12...v0.7.13). Status: published GitHub Release.

### Release contents
- Updated the package version, README version, and CHANGELOG entry.
- Application code and tests are unchanged from v0.7.12. The previous restart fix is not introduced again in this release.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.12...v0.7.13) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/2bf4eed964c0bc9ead3b843bd03eb45e6cf4b879).


## v0.7.12 — Verifying the old window has exited before update

Range: [v0.7.11 → v0.7.12](https://github.com/TH1NKFASTER/pudge/compare/v0.7.11...v0.7.12). Status: published GitHub Release.

### Updates
- Before installation, the old launcher and `pudge.app_entry` are force-terminated and process presence is checked again.
- If the old session remains active after the bounded wait, the updater fails before invoking the installer.
- Tightened the process-search pattern so it does not match the search command itself; added old-window regression coverage.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.11...v0.7.12) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/71bacb6ad19a91627c9227a67383c26776725af9).


## v0.7.11 — Homebrew discovery from the GUI

Range: [v0.7.10 → v0.7.11](https://github.com/TH1NKFASTER/pudge/compare/v0.7.10...v0.7.11). Status: published GitHub Release.

### Fix
- The installer now checks standard Apple Silicon and Intel Homebrew locations first, then falls back to `PATH`.
- The discovered directory is prepended to `PATH`, so in-app installation finds the same brew tools as Terminal launches.
- The Homebrew-required message remains for systems where no installation is actually found.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.10...v0.7.11) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/51fc7f85f063d0ea75a6593674e2eb2236b9f748).


## v0.7.10 — Update-download retries and waiting for the old process

Range: [v0.7.9 → v0.7.10](https://github.com/TH1NKFASTER/pudge/compare/v0.7.9...v0.7.10). Status: published GitHub Release.

### Updates
- Transport failures while downloading an update are retried automatically with increasing delays; partial files are removed before retry and SHA-256 is recalculated.
- Before installation, old Pudge processes are asked to exit and waited for within a bounded timeout; remaining processes are force-terminated.
- Removed the native WebView update confirmation that was shown with the Python host icon.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.9...v0.7.10) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/b9ca399db1bacee0517dea36b91ebfd199201764).


## v0.7.9 — Pudge icon when launched through Python

Range: [v0.7.8 → v0.7.9](https://github.com/TH1NKFASTER/pudge/compare/v0.7.8...v0.7.9). Status: published GitHub Release.

### Fix
- The native launcher passes the `AppIcon.icns` path, and the entry point sets the application icon through AppKit before starting the GUI.
- Fixed the default Python icon appearing instead of Pudge. Icon-load failure does not block application startup.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.8...v0.7.9) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/7b55ea902f52f9f1d4e7c52036142e77673460f6).


## v0.7.8 — Running the installer from ZIPs and isolating version checks

Range: [v0.7.7 → v0.7.8](https://github.com/TH1NKFASTER/pudge/compare/v0.7.7...v0.7.8). Status: published GitHub Release.

### Fixes
- Extracted `install.sh` is invoked explicitly through `/bin/zsh`, so updates no longer depend on the executable bit surviving ZIP extraction.
- Installed-package verification runs with `-I`; the current directory and Python environment variables can no longer shadow the installed version being checked.
- Added regression coverage for both scenarios.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.7...v0.7.8) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/34e862413be24a205bad6df7e54126d45e8cc7f0).


## v0.7.7 — Relaunching the app after updates

Range: [v0.7.6 → v0.7.7](https://github.com/TH1NKFASTER/pudge/compare/v0.7.6...v0.7.7). Status: published GitHub Release.

### Fix
- The installer and updater now account for the `pudge.app_entry` process introduced by the native launcher when stopping the old version.
- This prevents a live GUI session from being missed before replacement and reopening.
- Added tests that the new process name is wired into both update paths.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.6...v0.7.7) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/cf970be8de43b76dad6c77fced7c2d77ca0d37ec).


## v0.7.6 — Lightweight native macOS launcher

Range: [v0.7.5 → v0.7.6](https://github.com/TH1NKFASTER/pudge/compare/v0.7.5...v0.7.6). Status: published GitHub Release.

### Launch and updates
- Replaced the frozen PyInstaller runtime with a small native launcher that starts `pudge.app_entry` from the managed Python environment.
- The app bundle no longer duplicates Pudge, the Python standard library, or third-party packages; after updates, the installed wheel is executed.
- Preserved fast update mode and rollback for failed package/bundle replacement.
- The native launcher owns Pudge notifications, passes tool paths, and removes environment variables from the previous frozen runtime.
- Updated macOS bundle metadata, icon handling, and installer checks.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.5...v0.7.6) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/dc738823cb07cc8c7d319e2a43d51dd421a609c8).


## v0.7.5 — Fast updates with package rollback

Range: [v0.7.4 → v0.7.5](https://github.com/TH1NKFASTER/pudge/compare/v0.7.4...v0.7.5). Status: published GitHub Release.

### Updates
- `--update` preserves the existing Python environment and backs up the installed Pudge package before replacement.
- Package and app-bundle rollback are available on failure. The new bundle is prepared before the live application is replaced.
- Added reuse of a compatible launcher runtime and skipped reinstalling heavy OCR dependencies during fast updates.
- Cleared inherited Python/Tcl/Tk environment variables that could point builds at files from the old bundle.

### Home
- Ready episodes of currently airing titles now appear in New episodes ready, including titles outside the AniList CURRENT list, instead of incorrectly falling into Completed and ready.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.4...v0.7.5) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/f699386121ae14faafb524663b90bfdc70e5dab5).


## v0.7.4 — Torrent selection and native Jiten actions

Range: [v0.7.3 → v0.7.4](https://github.com/TH1NKFASTER/pudge/compare/v0.7.3...v0.7.4). Status: published GitHub Release.

### Anime and subtitle sources
- Added preference for suitable batch releases with stricter season and episode validation.
- Reworked seeder/leecher contribution to ranking so very large counts cannot overwhelm match quality without bound.
- Added a short qBittorrent candidate race that observes activity, chooses a winner, and cleans up losing jobs.
- Jimaku candidates with explicit AniList-ID or season/episode conflicts are rejected; special exact matches are preserved.
- Planning retry-download buttons are hidden for already-ready or actively downloading episodes but remain available for stalled and failed states.

### Light Novels
- Added Jiten study actions directly in the reader, persistence of the selected deck, and configurable study triggers.
- Furigana and underline visibility can be restricted by word state; text color and underline mode are configurable.
- Improved readings for inflected word forms; furigana is excluded from copied text and the main text sent for translation.
- Added local-LLM generation of reader styling CSS with result validation.
- Fixed secondary-click/trackpad context menus, stacking order, menu closing, filtered-marker visibility, and embedded JavaScript syntax.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.3...v0.7.4) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/ba200f83d97345ee3e24c99e007f85ae8e493ea5).


## v0.7.3 — Job Center, study tools, and initial Visual Novel support

Range: [v0.7.2 → v0.7.3](https://github.com/TH1NKFASTER/pudge/compare/v0.7.2...v0.7.3). Status: published GitHub Release.

### Background jobs and downloads
- Added Job Center with persisted history plus cancel/retry support for OCR, STT, import, and episode-search jobs.
- Downloading individual Planning episodes is now a background job: local files are checked first, then search uses available title variants.
- LN Nyaa search targets Literature / Raw, recognizes volume ranges, and selects the requested volume from batch torrents. After the selected volume is moved, the torrent is removed while keeping the needed file.
- Formalized episode-state transitions and their history so scans cannot downgrade already confirmed or user-managed states.
- Added optional built-in trial Jimaku key support for the first 48 hours. It applies only to builds that ship such a key; a personal key takes precedence.

### Reading and audio
- Added Planning filters/sorting based on Jiten data, expanded LN metadata, and wider audiobook playback cards.
- Added shared Jiten study-state color themes for LN, Manga, and VN, a dedicated pitch-accent color, and mora diagrams in word cards.
- LN gained inline pitch-accent diagrams, a visibility setting, numbered readings, and a character-name editor from the context menu.
- Added confirmed volume completion and local removal of completed volumes; local removal does not reduce AniList progress.
- LN and audiobooks auto-link on sufficiently reliable matches; audiobook entries can search for the corresponding LN.
- Paired-reading highlighting uses acoustic activity to account for pauses between phrases. Paired-audio controls moved into the reader toolbar.
- STT now exposes progress percentage, uses isolated temp files and the configured ffmpeg, and resumes unfinished jobs on startup.
- Fixed final-position persistence on Stop by pausing mpv first. Expanded chapter lists remain expanded during state refresh.

### Visual Novels and setup
- Added the initial VN subsystem: select a macOS window, start/stop capture, OCR text, and send recognized text to study tools.
- Added a Screen Recording permission shortcut and separate VN web modules. This is an initial implementation, not a claim of broad game compatibility.
- Added step-by-step Jimaku/AniList setup explanations; AniList refresh runs after credentials change.
- Fixed character-name editor overlap, search-suggestion placement, dependent-setting availability, and bitmap-subtitle state rendering.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.2...v0.7.3) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/d83752b0fe88fb2a36c28d56102fa2c1a09c109c).


## v0.7.2 — Paired reading, region OCR, and in-app updates

Range: [v0.7.1 → v0.7.2](https://github.com/TH1NKFASTER/pudge/compare/v0.7.1...v0.7.2). Status: published GitHub Release.

### Manga
- Reworked recognition into an “Apple Vision regions → MangaOCR crops” pipeline with nearby-rectangle merging and per-region result storage.
- Improved vertical and stylized text handling, overlay persistence across pages, tooltip closing on pointer exit, and scrolling while zoomed.
- Unified volume preparation and context actions into a shared menu and removed duplicate reader-handler registration.
- Added title rating, AniList relinking, and opening AniList from the linked cover.

### Light Novels and audiobooks
- Added LN↔audiobook linkage and paired reading with text/audio jumps, fragment highlighting, speed controls, and seeking.
- Japanese STT transcripts provide text anchors and chapter boundaries; alignment results are cached.
- Audiobooks gained a position bar, bookmarks, sleep timer, persistent speed, completion marking, and resume-with-rewind.
- EPUB import filters technical sections such as short colophons and author information that are not reading chapters.
- AniList character-name dictionaries help preserve names during translation, including unambiguous short forms.

### Planning and updates
- Added AniList search suggestions, LN/Manga ratings, and lazily loaded Jiten metadata for length, difficulty, and known-word coverage when a key is configured.
- Added manual updates from the UI: release installs download the requested version ZIP and verify SHA-256, with app-bundle rollback on failure.
- Development-checkout updates are allowed only from the official origin with a clean tree and a fast-forward path.
- Added replaceable ffprobe/AniList caches; reselecting an already open LN or Manga tab no longer reloads it unnecessarily.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.1...v0.7.2) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/d507cfbe27cbfe4662406a04d3392f0449329170).


## v0.7.1 — Small timeline cleanup

Range: [v0.7.0 → v0.7.1](https://github.com/TH1NKFASTER/pudge/compare/v0.7.0...v0.7.1). Status: published GitHub Release.

### Changes
- Removed the unused intermediate `new_boundaries` calculation from `_insert_override_segment`. The active boundary recomputation from segment ends remains unchanged.
- Updated the version number, README, and version assertion in tests.
- The v0.7.0 → v0.7.1 diff does not add a new subtitle pipeline or new readers; those larger changes belong to earlier tags.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.7.0...v0.7.1) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/0da50bbd7579307d67a4ea43f31219a2c5d18a88).


## v0.7.0 — Migration to the `pudge` package and expanded readers

Range: [v0.6.77 → v0.7.0](https://github.com/TH1NKFASTER/pudge/compare/v0.6.77...v0.7.0). Status: tag without a published GitHub Release.

### Package and installation
- Renamed the Python package from `anime_mpv` to `pudge`; imports, entry points, resources, build logic, and checks were updated. Pure file moves without content changes are not treated as new functionality.
- Updated branded paths and cleanup of artifacts left by the previous application name.

### Subtitles and anime
- Added a dedicated timeline-alignment algorithm that evaluates local windows, finds a sequential path, builds segments, and determines shift-change boundaries.
- Added separate refinement for episode start, the first line after a pause, and short transition regions; cue ordering and held-out-window behavior are validated.
- Added early rejection of dangerous ALASS discontinuities against the embedded track so expensive later processing cannot hide an already detected failure.
- Fixed absolute episode numbering sent to AniList: progress is mapped to the concrete season/cour entry, and AniList’s published episode count takes precedence over stale local hints.
- Added stage traces, a selected-episode diagnostic snapshot, and forced fresh subtitle selection.

### Manga, LN, and Audiobooks
- Added Manga Reader v2 with Apple Vision text regions, background volume OCR, cached results, and study tools for selected text.
- Manga is grouped by series and volume; AniList linkage propagates within the series. MangaOCR can be installed from the app with log viewing.
- Audiobooks can be imported from multi-file folders and mapped onto a shared timeline. Added stop, seek, speed changes, and record deletion.
- Shared reading tools support text parsing and study actions; LN translation language follows the application language.
- Expanded library context actions and tests for reading, audio, OCR, and timeline transitions.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.77...v0.7.0) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/5ff48bc0f09caea5c37415db9cb69cd5d7a47dd3).


## v0.6.77 — Preparation stages, first Manga support, and Audiobooks

Range: [v0.6.76 → v0.6.77](https://github.com/TH1NKFASTER/pudge/compare/v0.6.76...v0.6.77). Status: published GitHub Release.

### Subtitles
- Preparation is split into explicit discovery, normalization, synchronization, validation, and selection stages. Worker progress and job state are persisted for display and recovery.
- Subtitle upgrades are judged by the quality of the already prepared result; source filename ranking remains a discovery signal.
- Container chapters are used as additional edit boundaries. Added cacheable Japanese STT as a fallback timing reference.
- Local-LLM semantic subtitle validation is disabled by default; the main path relies on deterministic processing.
- Semantic anchors now include validation on held-out examples to reduce self-confirmation of the selected shift.

### Media and interface
- Added initial CBZ/ZIP manga import and reading with page persistence and lazy MangaOCR startup.
- Added audiobook import, chapter listing, and mpv playback with saved position.
- Settings are split into categories; initial setup and the Home attention block are simplified. Media and settings web modules were moved into separate files.

### Data and development
- Added versioned SQLite migrations and stage-state fields for background jobs.
- Backups scrub secrets from config and database data; restore preserves the user’s current secrets. Database pages are rebuilt after secret removal.
- Added license, development/security docs, CI checks, and integration tests for the new subsystems.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.76...v0.6.77) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/cccdf3314d5000d83ad403dfdfb884e88bfd6d72).


## v0.6.76 — Embedded-subtitle anchor lines

Range: [v0.6.75 → v0.6.76](https://github.com/TH1NKFASTER/pudge/compare/v0.6.75...v0.6.76). Status: published GitHub Release.

### Synchronization
- Added matching of Japanese lines against dialogue from the embedded English track to recover timing before the OP, after the OP, in the middle, and near the end of an episode.
- Matching allows unmatched English-only lines such as song lyrics; they are not forced to pair with Japanese cues.
- Timing corrections are applied in stable regions. A transition across the OP is constrained to the corresponding interval without Japanese dialogue.
- Corrections are validated by anchor support, residual error, cue-order preservation, and the absence of a meaningful degradation in global activity.
- The method is integrated into ALASS and constant-offset recovery, with diagnostics reporting which strategy was used.

### Interface
- Removed the repeated explanation of randomized rating order from the normal rating-dialog flow.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.75...v0.6.76) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/d7ff56658110d5eba449b32b136ac8e16b8b1969).


## v0.6.75 — Jimaku rate limiting and two timing plateaus around the OP

Range: [v0.6.74 → v0.6.75](https://github.com/TH1NKFASTER/pudge/compare/v0.6.74...v0.6.75). Status: published GitHub Release.

### Jimaku
- Added a process-shared request budget: an initial burst of four requests followed by replenishment at 20 requests per minute.
- Concurrent calls reserve different future slots, reducing the chance of synchronized retries hitting the API at once.
- Changing the API key resets the previous key’s budget; a damaged budget file no longer blocks the provider entirely.

### Synchronization
- Added detection of stable shift clusters before and after the opening, allowing the two regions to be corrected independently.
- Noisy, weakly supported, or nearly identical regions are discarded so the algorithm does not invent an artificial timing jump.
- Updated the synchronization fingerprint so rebuilt results use the new algorithm.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.74...v0.6.75) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/42a145f590a5aed5849803b7bab7dee9ec5f41c6).


## v0.6.74 — Consistent semantic validation

Range: [v0.6.73 → v0.6.74](https://github.com/TH1NKFASTER/pudge/compare/v0.6.73...v0.6.74). Status: published GitHub Release.

### Subtitles
- Semantic validation now considers per-example scores when aggregate fields returned by the local model contradict each other.
- Unanimous, near-unanimous, and weaker example agreement are distinguished, with different temporal-activity requirements for each level.
- Strong text agreement may pass with moderate activity agreement, but partial semantic agreement does not bypass stricter timing validation.
- Bumped the semantic-cache version.

### Diagnostics
- Preparation and synchronization messages now follow the selected UI language, including English diagnostic reasons.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.73...v0.6.74) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/eb8f1f35558a60881e1b4c68e4d4a6408a8a66e3).


## v0.6.73 — LN position persistence and Jimaku rate-limit handling

Range: [v0.6.72 → v0.6.73](https://github.com/TH1NKFASTER/pudge/compare/v0.6.72...v0.6.73). Status: published GitHub Release.

### Reader
- LN position is saved before closing the reader or changing chapters, then restored after the page is built.
- Both vertical scrolling and horizontal paged reading are covered. Scroll saves are debounced to coalesce frequent events.
- Increased the maximum text width to 2400 px; dictionary cards now use clearer study-state names and ruby markup for readings.

### Jimaku
- HTTP 429 establishes a shared cooldown persisted on disk; new requests respect it instead of retrying immediately.
- During a rate limit, a previously saved response is used when available. `Retry-After` is honored with a bounded maximum wait.
- A job deferred because of the service limit is returned to the queue without increasing the media-preparation failure count.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.72...v0.6.73) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/e4f6d0d4585c9ce9c80204330b640c19b37fcbff).


## v0.6.72 — qBittorrent paths and persisted synchronization results

Range: [v0.6.71 → v0.6.72](https://github.com/TH1NKFASTER/pudge/compare/v0.6.71...v0.6.72). Status: published GitHub Release.

### Downloads and subtitles
- Added recovery for qBittorrent downloads in `missingFiles` state when files moved under the new library root after the Anime MPV → Pudge rename. Pudge points qBittorrent at the existing new location and requests a recheck.
- Added location changes and forced file verification to the qBittorrent provider.
- Extended migration of previously synchronized Jimaku subtitles: selection history can now identify a stale intermediate result even after the original alignment cache has been removed.

### Light Novels and settings
- Linked LN cards now include an AniList action and a revised metadata/action layout.
- Clarified AniList, Jimaku, LLM, and qBittorrent explanations and grouped related settings more consistently.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.71...v0.6.72) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/ac683525577c89e838d733446fa5a7056a7e5c1c).


## v0.6.71 — Preparation recovery and installing the current source tree

Range: [v0.6.69 → v0.6.71](https://github.com/TH1NKFASTER/pudge/compare/v0.6.69...v0.6.71). Status: published GitHub Release.

### Fixes
- qBittorrent Web API failures or temporary unavailability no longer prevent ready-to-run subtitle jobs from being processed.
- Failure to show the native “preparation completed” notification is logged without invalidating the job result.
- Added selective rebuilding of stale playback SRTs originating from synchronization caches. The final pipeline result is cleared as well, while manually selected subtitles are protected from this migration.
- Simplified the explanation in the rating dialog.

### Installation and development
- Installing from a Git checkout now builds a wheel from the current source tree in a temporary directory. An old wheel next to the installer no longer determines what code gets installed.
- Added a pre-push hook that runs tests in four batches and rejects the push if any batch fails; `.venv-test` is ignored by Git.
- Fixed v0.6.71 version metadata and the corresponding checks.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.69...v0.6.71) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/32f46a90501beb3a98adc59ba332a7044cd8a6c9).


## v0.6.69 — Subtitle waiting and constant-offset search

Range: [v0.6.68 → v0.6.69](https://github.com/TH1NKFASTER/pudge/compare/v0.6.68...v0.6.69). Status: tag without a published GitHub Release.

### Subtitles and performance
- Reworked constant-shift search: coarse hypotheses are evaluated first, then only the best sufficiently distinct candidates are refined. Duplicate evaluations of the same shift are eliminated.
- Reduced the number of initial hypotheses and added the `candidate_evaluations` counter to expose the real cost of the search.
- Bumped the synchronization cache key so results from the previous algorithm cannot masquerade as new ones.

### Interface
- Deferred subtitle jobs no longer keep the UI in an active Checking state until their retry time arrives.
- Background polling now takes the nearest scheduled retry into account; manual refresh remains available when jobs are only waiting for their scheduled time.

[Source diff](https://github.com/TH1NKFASTER/pudge/compare/v0.6.68...v0.6.69) · [Version commit](https://github.com/TH1NKFASTER/pudge/commit/c77b259782ef84f9b19a05d5bb3fd2c7f9d51c4e).


## v0.6.68

## Development and GitHub

Source development instructions are in `DEVELOPMENT.md` (archived locally).
Release/tag workflow is in `RELEASING.md` (archived locally).

GitHub Actions runs the full test suite in four deterministic macOS batches. Pushing a version tag such as `v0.6.68` builds and publishes the matching macOS release ZIP automatically.

## v0.6.68

- Restored constant-offset subtitle onset/activity hypotheses between rejected embedded-reference ALASS and audio/FFT fallback. Each plausible global shift is semantically rechecked at the shifted timestamps before it can be used.
- Exact AniList/Jimaku episode identity no longer overrides severe local timing failures such as full-range oscillation or large multi-window jumps. This prevents a known BLEACH absolute E43 DSNP/TVA case from accepting a globally wrong ffsubsync clock.
- Added regression coverage for BLEACH E43 and for constant-offset recovery before audio fallback.

## v0.6.62

- Fixed Jiten API routing to the current `/api/reader/*` endpoints and fail-fast behavior for deterministic 4xx responses.
- Light Novel import now supports multiple EPUB/TXT files and extracts embedded EPUB covers for WKWebView.
- Imported novels can search the full AniList NOVEL catalog and bind titles that were not already in the user's Planning list.
- AniList MANGA/NOVEL Planning entries are shown together with anime Planning.
- Moved all Light Novel configuration into Settings; renamed Watching to Anime and placed Light Novels directly below it.
- Kept Jiten chapter parsing cached by text hash while reducing unnecessary retry delays.

## v0.6.61

- Added the first Light Novels module: EPUB/TXT library, chapter reader, reading progress and persistent Jiten parse cache.
- Jiten `reader/parse` is used as the single tokenizer/parser; current + next chapter is the default prefetch policy with throttling/backoff.
- Added direct Jiten and JPDB API-token study actions, card-state CSS classes, furigana toggle and custom reader CSS.
- Added AniList NOVEL linking/status: opening Planning moves it to Current; finishing a volume updates `progressVolumes` and can complete the title. Strong title matches bind automatically.
- Added Nyaa literature search and optional next-volume auto-download to qBittorrent category `pudge-ln`; completed EPUB/TXT files are discovered automatically.

- Manual Refresh now waits for active maintenance instead of silently skipping, and searches missing Nyaa releases before long subtitle preparation.
- Restores prepared subtitle selections whose cache paths moved during the Anime MPV -> pudge rename.
- Fixes false `aligned_too_long` rejection when a movie subtitle already contains long sign/SFX cues.

## v0.6.58

- Renamed the product to **pudge** and added migration of the old default app/config/data/cache/library paths.
- Preserved the existing macOS bundle identifier so notification/folder permissions survive the visible rename; old Dock pins get a hidden compatibility app link and Dock refresh.
- Migrates legacy qBittorrent `anime-mpv` torrents to the `pudge` category without touching unrelated torrents.
- Repairs stale `catmahjong.mp4` → `Mahoutsukai no Yoru` associations even when an obsolete torrent hash survived in the episode row.
- Refresh/cleanup now recursively removes empty directories below the managed anime folder.

## v0.6.56

- Configurable mpv shortcuts now use key capture; app navigation stays standard/dynamic.
- Centralized product branding in `pudge/brand.env` with `rename_brand.py`.
- Fixed false local movie matches, relation alternative previews, conditional subtitle-upgrade settings, Library duration, and energy diagnostics scoping.

- Polychrome one-shot animation is 1.5x slower, no longer double-starts, and hover triggering survives card rerenders.
- Waiting-for-subtitles cards now resolve split-cour absolute episode numbers before choosing their status.
- Automatic watch completion is enabled by default and groups threshold + max-minutes controls under one toggle.
- Added configurable pudge and mpv shortcuts.
- Library uses singular `Episode:` for one local episode and displays relative split-cour numbering.
- Added opt-in low-overhead energy diagnostics logs under `~/Library/Logs`.
- Preferred resolution is now a standard-resolution selector with `Higher is better`.

## v0.6.54

- Removed the 15-second full UI-state rebuild that caused measured idle CPU spikes on both Watching and Settings.
- The existing lightweight ready watcher now checks two tiny SQLite invalidation counters in one call and only requests `get_state_fast()` when rendered data actually changed.
- UI-relevant database changes bump a cross-process `ui_state_version`; playback heartbeat updates are deliberately excluded so active mpv playback does not cause constant UI rebuilds.
- Ready notifications remain near-instant because the 1-second watcher is preserved, now without a separate 15-second polling loop.

## v0.6.53

- Reduced idle energy use on the Watching page: polychrome covers keep their foil appearance but no longer run permanent CSS animations. Motion is now a short one-shot when Watching becomes active, the window regains focus, or a cover is hovered.
- Background UI polling now uses cached storage data instead of recursively rescanning the video library every 15 seconds. Full storage usage is still refreshed during startup/manual Refresh.

## v0.6.52

- Why not ready / Preparation job diagnostics now follow the selected UI language. English UI translates legacy Russian prepare-job status lines at display time, including already persisted jobs, while technical markers such as `PREPARE_STATUS` remain unchanged.

## v0.6.51

- Continue Watching now identifies AniList movies explicitly and shows **Movie • resume at …** instead of **Episode ?**.

## v0.6.49

- Nyaa settings now include **Only trusted groups for automatic downloads**. It is off by default; when enabled, both automatic missing-episode downloads and automatic upgrades reject every uploader outside the trusted-groups list. Manual Find episode downloads remain available.
- mpv no longer shows the startup OSD announcing when AniList will count the episode; tracking still works silently and manual/status messages remain unchanged.
- Automatic Nyaa downloads now accept confirmed absolute-episode aliases even when torrent season numbering differs from AniList (for example BLEACH local episode 3 = absolute S17E43/E43).
- Exceptionally strong exact episode matches can auto-download from an unlisted uploader when the title/episode/size/seed evidence is strong enough, while weak untrusted matches remain blocked.
- Automatic refresh now searches the same five title aliases as Find episode, while retaining its wall-clock search budget.

## v0.6.47

- Opening the app now runs the same full local maintenance pipeline as manual Refresh: unresolved subtitle jobs are force-requeued and processed before missing-release and upgrade searches.
- AniList automatic progress now requires both the watched-percentage threshold and a configurable maximum number of minutes remaining. The default cap is 10 minutes, preventing long movies from being counted too early.

## v0.6.44

- OCR legacy provenance now recognizes cleaned playback SRTs from v10/v11/v12 and old final-pipeline manifests.
- When OCR is disabled, startup/maintenance immediately invalidates legacy OCR-derived SRTs instead of waiting for the setting toggle to happen again.
- Apple Vision OCR filters probable furigana/ruby rows spatially: small kana readings above larger base text are removed while normal same-size multiline dialogue is preserved.
- OCR cache generation was bumped, so previously OCRed bitmap subtitles are rebuilt with the new furigana cleanup when OCR is enabled.

## v0.6.42

- OCR-generated SRTs now keep explicit provenance. Turning OCR off immediately invalidates them and moves affected unwatched videos to `Waiting for text subs` when a bitmap source is still present.
- Settings changes that affect subtitle readiness return a reconciled UI state immediately and queue high-priority subtitle work without waiting for Refresh.
- Jimaku key/subtitle-folder changes immediately requeue unresolved subtitle jobs; watched-folder changes trigger an immediate library reconciliation.
- Foreground polling is faster near torrent completion (2 s at 98%+) and immediately processes high-priority subtitle jobs.
- Legacy OCR results from older releases are recognized from OCR/playback cache lineage and invalidated safely.

## v0.6.41

- Revalidate watched-folder auto-imports even after they reached `ready`, while preserving watched/resumable/torrent-managed rows and skipping destructive cleanup on AniList network errors.
- Future / `NOT_YET_RELEASED` anime can never appear in Ready/Waiting home sections; confirmed local files remain visible in Library.
- Library marks files imported from watched media folders explicitly.
- Regression guard for `catmahjong.mp4` falsely matching `Mahoutsukai no Yoru` through the short synonym `Mahoyo` under the historical 58% fuzzy fallback.

## v0.6.40

- Strict watched-folder matching rejects arbitrary local videos and removes unresolved false imports.
- External scans no longer fall back to permissive legacy fuzzy title matching.

- Hide `Why not ready` in the **Caught up** section.

## v0.6.37

- Settings: removed the long integration hint and compacted Watch queues so they no longer overflow narrow windows.
- Library: added multiple watched media folders and multiple subtitle folders. External video files are matched to AniList from the filename (including season numbers) and imported into Library automatically.
- AniList: added a setting to add imported anime when watched progress is recorded.
- Jimaku: transient DNS/connect failures are retried three times and can fall back to the last positive cached API response.
- Nyaa: releases matching the preferred resolution receive +10 additional score.
- Watch queues: hidden for not-yet-released anime, hidden when no next local episode exists, and the action shows the actual number of available episodes.
- Planned: removed `Why not ready`.
- Relation graph: recap/compilation/alternative movies are collapsed into a small `Alternative` shelf above their main adaptation instead of occupying full-size graph nodes.
- Rating roulette: changed to a bad→good red/orange→green/blue scale, so high scores are no longer red.
- Cleanup: removes the immediate anime directory after auto-delete when it is completely empty.
- Hyakkano S03E05: duplicated overlapping English SFX cues are ignored as cold-open anchors; the first Japanese dialogue is anchored to the first unique English dialogue while the post-opening timeline stays unchanged.
- Final pipeline cache bumped to v9; playback SRT generation bumped to v12 / validation generation 13.

## v0.6.36

- Piecewise synchronization no longer interpolates the cold-open offset across a long gap without dialogue; the next stable clock is used immediately after the opening/title card.
- Fixed Hyakkano S03E05: the first line after a 106-second gap now receives +0.35s instead of an incorrect +2.26s.
- Existing playback SRTs are automatically rebuilt.

- Fixed grouped `1–3 ↔ 1–3` synchronization: a long English cue no longer stretches or compresses the internal boundaries of Japanese SRT cues.
- A split/merge group now transfers only the shared local shift, preserving the original durations and pauses of the Japanese subtitles.
- Added a quality gate: a correction is rejected when it barely improves timing activity or materially changes cue durations.
- Previously prepared playback SRTs are automatically queued for revalidation.

## v0.6.34

- Increased the native SRT format bonus from 12 to 16 points.
- SRT now has a 10-point advantage over ASS and an 11-point advantage over SSA before timing-quality evaluation.
- Materially better ASS/SSA candidates still win through the embedded-reference activity check; invalid SRT files remain rejected.

## v0.6.33

- SRT now wins embedded-reference candidate selection when activity differs by no more than 0.005.
- ASS/SSA still wins when it is materially better or the SRT structure is invalid.
- Final pipeline cache bumped to v6 so existing episodes are re-evaluated with the new rule.

## v0.6.32

- Added group-aware embedded-reference timing refinement for subtitle tracks whose translations split dialogue differently (`1–3 Japanese cues ↔ 1–3 English cues`).
- The refinement uses the stable pre-piecewise ALASS clock for matching, so a false local piecewise shift cannot hide the correct cue groups.
- Small cue boundaries are distributed proportionally inside the matched reference phrase while preserving cue order and limiting every correction to 1.6 seconds.
- Grand Blue S03E05 regression data matches 202 dialogue groups, including 90 split/merge groups, covering about 96% of dialogue cues.
- Existing generated playback subtitles are automatically requeued once after upgrading.

## v0.6.31

- Continue Watching is rendered above New episodes ready and Completed & ready.
- Added a regression test that locks the home-page section order.
- Activity now uses anime titles for torrent downloads, subtitle jobs, and release-upgrade history; technical release filenames are secondary details instead of AniList IDs.

## v0.6.30

- Continue Watching now has priority over Ready sections whenever a mid-episode position exists.
- Closing MPV mid-episode immediately refreshes the home page and exposes the saved resume point.
- Normal completion and AniList tracking behavior are unchanged.

## v0.6.29

- Added a managed aria2c torrent backend. qBittorrent remains preferred when enabled; otherwise pudge starts a private local aria2c RPC process and keeps automatic downloads, progress monitoring, completion detection, cleanup, and release upgrades working.
- The macOS installer installs aria2 automatically, records its absolute path for Finder and LaunchAgent environments, and enables the fallback for existing installations.
- Settings and Activity now describe the active torrent backend and provide a direct aria2 connection test.
- Initial setup now explains that qBittorrent is optional: aria2 still downloads automatically, while qBittorrent provides richer categories, tags, and torrent-management controls.
- Release upgrades are now configurable and visible in Activity, with manual checks, score thresholds, cooldowns, and retained upgrade history.
- Japanese subtitle selections now have history and safe automatic upgrades: the current subtitle is backed up and replaced only when the new candidate clears the configured score gain. Manual subtitle selections are protected.
- Added smart Watch queues for the next local episodes or an entire ready franchise in watch order. The next item launches only after the current episode is actually marked watched.
- Added full application backup and restore for settings, database state, mappings, graphs, queues, histories, and generated cached subtitles. Video and torrent payloads are intentionally excluded.
- Keeps the startup polychrome and compact/full graph refresh fixes from v0.6.26.
## Changes

- Subtitle preparation now always retries after the configured subtitle-check interval for missing subtitles, rejected candidates, missing 7-Zip, OCR/synchronization failures, and other local conditions. Progressive one-hour/six-hour backoff is reserved for DNS, connection, HTTP 429/5xx, and other external network failures. Existing long pending delays are reset once after upgrading.
- Fixed the installer version check: it now derives the expected version from the bundled wheel instead of using a hard-coded release number.
- Includes the experimental Activity, diagnostics, Subtitle Inbox, manual subtitle selection, OCR quality checks, and Repair Library features from v0.6.17.

- Optional background OCR for image subtitles. Text subtitles always have priority; when only PGS/SUP is available, Apple Vision converts it to cached SRT during subtitle preparation, before playback.
- OCR-generated SRT is handled as a normal ready subtitle, so the episode moves to Ready and receives the polychrome card effect.
- Cached Watch Order remains fully hidden until its graph and cover images are ready for the first visible frame. Diagnostic timing events are written to the application log.
- AniList `RELATED` relations are excluded from graph construction, compact relations, and old cached graph rendering.
- Library episode columns expand per entry so labels such as `Episode 11` do not wrap.
- Clicking a Library card opens its AniList page; episode controls keep their existing actions.
- Polychrome animations are force-restarted when the app or Watching tab becomes active.
- `Cmd+1`, `Cmd+2`, `Cmd+3`, and `Cmd+4` switch to Watching, Planning, Library, and Settings.
- The random score picker is now a one-second decelerating fortune wheel with larger middle-score sectors and no extra cooldown.
- Includes the complete source tree and test suite.

## Install

```bash
cd ~/Downloads
rm -rf anime-mpv
unzip anime-mpv-macos-v0.6.44.zip
cd anime-mpv
./install.sh
```

# Kindle Language

A Kindle Vocabulary Builder trainer with a local app and a multiuser hosted app. Import `vocab.db` as often as you like, practice words in their original reading context, and rate each review to schedule the next one.

## Hosted website

The public website is in [web/](web/README.md). Visitors can create separate email/password accounts, import their own Kindle `vocab.db`, and learn English and Spanish words with definitions, retrieval quizzes, and the published FSRS spaced repetition scheduler. The website can be published on GitHub Pages with Supabase for private per-user storage. The setup steps and database schema are in [web/README.md](web/README.md).

## Automatic hosted sync on macOS

`hosted_sync.py` checks for a connected Kindle once a minute through a mounted USB volume or OpenMTP's bundled `mtp-cli`. It hashes the file, so an unchanged database makes no network request. A changed file is parsed locally; extracted words are sent to the paired Supabase account. New words get English Wiktionary definitions (English-English or Spanish-English). Review history and edited meanings are kept. This uses no AI API or Codex credits.

On the Mac that connects to the Kindle:

1. Install OpenMTP at `/Applications/OpenMTP.app` if your Kindle uses MTP. Quit the OpenMTP window before automatic checks; its USB claim can prevent the helper from reading the device.
2. Set `KINDLE_SUPABASE_PUBLISHABLE_KEY` to the same **publishable** key used by the hosted website. This is a public client key, never a service-role key.
3. Run `python3 hosted_sync.py pair`, then click **Connect this Mac** on the website's Import page while signed in. Pairing is accepted only from this website on `127.0.0.1` and closes after two minutes. If Chrome cannot complete that local request, click **Download pairing file**, then run `python3 hosted_sync.py pair-file` within five minutes. The temporary file is deleted after successful pairing. Sign in again on the website afterward so the browser has a separate session from the helper. A refresh token is stored with owner-only permissions in `~/Library/Application Support/Kindle Language/hosted-sync/`.
4. Run `python3 hosted_sync.py install`. It copies the helper outside macOS's protected Documents folder. The macOS LaunchAgent runs on login and once per minute thereafter. Run `python3 hosted_sync.py once` to test an immediate sync. Logs are in the same Application Support folder.

To stop it, run `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.kindlelanguage.hostedsync.plist`. To disconnect this Mac from your account, also delete `~/Library/Application Support/Kindle Language/hosted-sync/hosted_sync_session.json`.

## Run the local version

On macOS, double-click **Start Kindle Language.command**. It starts the app in the background and opens your default browser. Use Safari or Chrome for the local address; Codex's in-app browser may not be able to reach it. You can close the Terminal window after it says the app is ready. If macOS asks for confirmation the first time, right-click the file and choose **Open**.

You can also start it from a terminal:

Requires Python 3.9 or newer. No packages or accounts are needed.

```bash
python3 app.py
```

Open **http://127.0.0.1:8000** in your browser. To use another port, run `PORT=8080 python3 app.py`.

## Import your words

1. Connect your Kindle to your computer with USB.
2. Find `system/vocabulary/vocab.db` on the Kindle. On macOS, the path is often `/Volumes/Kindle/system/vocabulary/vocab.db`; enable hidden files if `system` is not visible.
3. Open **Import** and choose the file. Repeat daily or weekly whenever you connect the device.

Each import adds new English and Spanish words and updates the latest sentence and book for existing ones. Choose **All**, **English**, or **Spanish** on the Study and Words pages. Meanings and review history remain yours. Kindle's database does not include dictionary definitions, so you can add a short meaning on the **Words** page. You can also add words manually.

When a Kindle appears as a normal USB drive, the running app checks for `vocab.db` every 20 seconds and imports any changes. You can also click **Check connected Kindle** on the Import page or double-click **Sync Kindle.command**. The script skips unchanged files and keeps your review progress.

Some newer Kindle models use MTP over USB and do not appear in `/Volumes`. For those, copy `system/vocabulary/vocab.db` to your Mac with an MTP file manager. Put the copy in **Downloads** or **Desktop** and double-click **Sync Kindle.command**, or choose the file on the app's Import page. The script reimports a copied file without resetting your progress.

The app and its database stay on this computer. With the macOS starter, learning data is stored in `~/Library/Application Support/Kindle Language/data/learning.db`; back up that file to keep your progress. When running `python3 app.py` directly, it uses the project's `data/learning.db`. The server listens only on `127.0.0.1`.

## Practice

The quiz hides a looked-up word in its reading sentence when possible. Otherwise, it asks you to recall its meaning. After revealing the answer, rate your recall:

- **Again**: retry in 10 minutes.
- **Hard**: review soon.
- **Good**: use the normal spaced review interval.
- **Easy**: wait longer before the next review.

## Test

```bash
python3 -m unittest -v test_app.py
```

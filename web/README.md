# Hosted app

The website is a public static app. Anyone may visit it without a ChatGPT or OpenAI account. Each visitor can create an email/password account. Supabase Auth and Postgres Row Level Security keep their vocabulary separate.

## Set up the database

1. Create a Supabase project.
2. Run [schema.sql](schema.sql), then [002_import_batch.sql](migrations/002_import_batch.sql), [003_dictionary_meanings.sql](migrations/003_dictionary_meanings.sql), and [004_quiz_actions.sql](migrations/004_quiz_actions.sql), in its SQL Editor.
3. In Authentication, enable email/password sign-up. Set the Site URL to the published site and add it to the Redirect URLs. Configure custom SMTP before opening registration to the public. Supabase’s built-in mailer only sends to project team members and has a two-emails-per-hour limit. Keep email confirmation enabled.
4. Copy the project URL and **publishable** key from Project Settings. Never use a secret or service-role key in the browser.

## Run locally

Copy `config.example.js` to `public/config.js` and fill in the project URL and publishable key. Then:

```bash
npm ci
npm run dev
```

## Publish on GitHub Pages

Push the repository to GitHub. Under Settings → Secrets and variables → Actions → Variables, add `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`. In Settings → Pages, select **GitHub Actions** as the source. Push to `main` or run the workflow manually. Add the resulting Pages URL to the Supabase Site URL and Redirect URLs.

The `vocab.db` file is opened by the visitor's browser and parsed there. Only extracted words, context, suggested definitions, and review data are stored in that visitor's account. The file itself is not uploaded. Importing the same file again keeps edited meanings and review history. Definitions come from English Wiktionary: English-to-English for English words and Spanish-to-English for Spanish words. The first dictionary sense may not fit the book sentence, so learners can edit it. Dictionary text is licensed CC BY-SA 4.0; the app links back to Wiktionary.

For automatic USB imports on a Mac, use the repository's [local sync helper](../README.md#automatic-hosted-sync-on-macos) and pair it from the Import page. Its one-minute checks run through macOS, with no AI API calls.

## Study design

The app uses the published `ts-fsrs` scheduler with 90% desired retention. Reviews due today come first; new words fill the remainder of the chosen daily target (default 25). It presents an English meaning and optionally a masked Kindle sentence, then asks the learner to recall the word. A hint reveals about 20% of the letters. A correct answer counts as **Good**, including after a hint; an incorrect or blank answer counts as **Again**. One button saves the outcome and continues. **Skip today** hides a word until the next local midnight without recording a review. **Delete word** is available before and after checking an answer; deleted Kindle words stay deleted on later imports. A word needs a meaning before it enters the quiz. **Find missing definitions** fills gaps after import. Words may also be marked **Done** (reversible).

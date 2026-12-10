# Hosted app

The website is a public static app. Anyone may visit it without a ChatGPT or OpenAI account. Each visitor can create an email/password account. Supabase Auth and Postgres Row Level Security keep their vocabulary separate.

## Set up the database

1. Create a Supabase project.
2. Run [schema.sql](schema.sql) in its SQL Editor.
3. In Authentication, enable email/password sign-up. Set the Site URL to the published site and add it to the Redirect URLs. Set up a mail provider before inviting a large public audience; the default email service has limits.
4. Copy the project URL and **publishable** key from Project Settings. Never use a secret or service-role key in the browser.

## Run locally

Copy `config.example.js` to `public/config.js` and fill in the project URL and publishable key. Then:

```bash
npm ci
npm run dev
```

## Publish on GitHub Pages

Push the repository to GitHub. Under Settings → Secrets and variables → Actions → Variables, add `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`. In Settings → Pages, select **GitHub Actions** as the source. Push to `main` or run the workflow manually. Add the resulting Pages URL to the Supabase Site URL and Redirect URLs.

The `vocab.db` file is opened by the visitor's browser and parsed there. Only extracted words, context, and review data are stored in that visitor's account. The file itself is not uploaded. Importing the same file again keeps meanings and review history.

## Study design

The app uses the published `ts-fsrs` scheduler with 90% desired retention. Reviews due today come first; new words fill the remainder of the chosen daily target (default 25). It presents an English meaning and optionally a masked Kindle sentence, then asks the learner to recall the word and rate the result. A word needs a meaning before it enters the quiz. The **Find a definition** action retrieves an English definition from Wiktionary for English and Spanish words; the learner can edit it. Words may be marked **Done** (reversible) or permanently deleted.

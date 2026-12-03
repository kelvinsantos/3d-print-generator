# Accounts & subscriptions setup

The app runs fine without any of this. Until the env vars below are set,
everything is free and nobody needs to sign in. Once they are set:

- anyone can upload, design, and see the 3D preview (the preview meshes are
  look-alikes that can't be printed into a working clicker)
- downloading the printable STL/3MF files needs a signed-in **Pro** subscriber
- sign-in is Supabase (email magic link, optionally Google); payments are
  Stripe Checkout + Stripe customer portal. There's no database of our own:
  Stripe is the record of who's subscribed.

Do everything in **Stripe test mode** first, then repeat the Stripe part in live mode.

## 1. Supabase (sign-in)

1. Create a free project at <https://supabase.com/dashboard>.
2. **Authentication → URL Configuration**
   - Site URL: `https://clicker-generator.onrender.com`
   - Redirect URLs: add `https://clicker-generator.onrender.com/` and `http://localhost:8000/`
3. **Authentication → Sign In / Providers**: Email is on by default (magic links).
   *Optional:* enable Google. It needs an OAuth client from Google Cloud Console
   with redirect URI `https://<your-project>.supabase.co/auth/v1/callback`.
4. **Project Settings → API**: copy the **Project URL** and the **anon / publishable key**.
   Both are public values that ship to the browser. Never use the `service_role` key here.
5. Supabase's built-in email sender is only for testing and allows a few emails
   per hour. Before launch, set up custom SMTP (e.g. Resend, Postmark) under
   **Authentication → Emails → SMTP Settings**.

## 2. Stripe (subscriptions)

1. In the Stripe Dashboard (test mode), go to **Product catalog → Add product**, "Clickerforge Pro", with two
   **recurring** prices: monthly (e.g. $5) and yearly (e.g. $40). Copy both
   **price IDs** (`price_...`).
2. **Settings → Billing → Customer portal**: activate it. Allow canceling, and
   switching between your monthly and yearly prices.
3. **Developers → API keys**: copy the **secret key** (`sk_test_...`). Use a
   restricted key if you prefer, with write access to Customers, Checkout Sessions,
   Customer portal and read access to Prices and Subscriptions.
4. Before going live, fill in your business details and a public support email
   and terms/refund policy (Stripe requires these), then create the same product and
   prices in live mode and use the live key and live price IDs.

No webhook is needed: the app asks Stripe for the user's subscription
directly (cached for a minute).

## 3. Render

Service **clicker-generator → Environment → Add environment variable**:

| Key | Value |
|---|---|
| `SUPABASE_URL` | Supabase Project URL |
| `SUPABASE_ANON_KEY` | Supabase anon / publishable key |
| `STRIPE_SECRET_KEY` | `sk_test_...` (later `sk_live_...`) |
| `STRIPE_PRICE_MONTHLY` | monthly `price_...` |
| `STRIPE_PRICE_YEARLY` | yearly `price_...` |

Save, then **Manual Deploy → Deploy latest commit**. Billing switches on
automatically when the Supabase and Stripe values are present (the yearly price is optional).

## 4. Try it (test mode)

1. Open the site, design a clicker, click a download, and sign in with your email.
2. Click **Get Pro**, then pay with Stripe's test card `4242 4242 4242 4242`,
   any future expiry date, and any CVC.
3. You land back on the site with **Pro**, and downloads work.
4. Account menu → **Manage subscription** → cancel. Access stays on until
   the end of the paid period, as Stripe reports it.

## Local development

Put the same values in a `.env` file (see `.env.example`; it's git-ignored), then:

```bash
.venv/bin/uvicorn app.server:app --reload --env-file .env
```

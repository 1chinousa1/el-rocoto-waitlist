# Going live on a budget

This puts the app online so no computer at the restaurant has to stay on. The host tablet and guests'
phones only need internet.

| Piece | Service | Rough monthly cost |
| --- | --- | --- |
| App | Fly.io, one small always-on machine (256 MB) | about $2 |
| Database | Neon free tier (Postgres) | $0 |
| Texts | Twilio toll-free number | about $2 for the number + about 1¢ per text |
| Domain | `waitlist.elrocoto.app` (only if you don't already own `elrocoto.app`) | about $15 a year |

Prices are approximate (mid-2026); check each site before signing up.

**What keeps the texting bill low.** [`fly.toml`](../fly.toml) turns off the optional texts, so a
guest gets at most:

- **Waitlist:** one text, "your table is ready". There's no join text, so guests can't cancel
  themselves; staff mark them no-show instead, and no no-show text is sent.
- **Reservations:** one text with the 6-digit code. The confirmed page shows the cancel link and
  asks the guest to bookmark it.

To bring a text back, change its line in `fly.toml` to `"true"` and push (see step 7).

Commands are for PowerShell on this PC, run from the project folder.

---

## 1. Fly.io account and CLI

1. Sign up at <https://fly.io> and add a payment card (Fly bills by usage; there's no free plan).
2. Install the CLI:

   ```powershell
   winget install --id Fly-io.flyctl -e
   ```

   Close and reopen the terminal, then sign in:

   ```powershell
   flyctl auth login
   ```

3. Create the app from the existing config (don't let it overwrite `fly.toml`):

   ```powershell
   flyctl launch --no-deploy --copy-config --name el-rocoto-waitlist --region lax
   ```

## 2. Free database on Neon

1. Sign up at <https://neon.tech> and create a project. Pick region **AWS US West (Oregon)**, the
   closest to LA.
2. On the project dashboard, click **Connect** and copy the connection string. **Turn "Connection
   pooling" off** first: the app needs the direct connection (the host name has no `-pooler` in it).
   It looks like:

   `postgresql://neondb_owner:PASSWORD@ep-something-123456.us-west-2.aws.neon.tech/neondb?sslmode=require`

3. Save it as a Fly secret (paste your string between the quotes):

   ```powershell
   flyctl secrets set "DATABASE_URL=postgresql://...neon.tech/neondb?sslmode=require"
   ```

The free tier pauses the database after a few minutes with no traffic. The first request after a
pause takes about a second longer; after that it's normal speed.

## Set the staff PIN

The host screen stays locked on a public address until a PIN is set. Pick your own 6-digit PIN
(not 123456 or the street number) and replace the zeros:

```powershell
flyctl secrets set STAFF_PIN=000000
```

Then add the random key that signs the tablets' sign-in:

```powershell
flyctl secrets set "SECRET_KEY=$([guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N'))"
```

Staff type the PIN once per tablet; it stays signed in for 30 days. To change the PIN, run the
first command again with the new one, which signs every tablet out.

## 3. First deploy (texts still only logged)

```powershell
flyctl deploy
```

This builds the image, creates the tables, and starts the app. Check it:

```powershell
flyctl status
```

Open <https://el-rocoto-waitlist.fly.dev/host> on the tablet. Until the custom domain is ready
(step 6), make the links in texts use the Fly address:

```powershell
flyctl deploy --env PUBLIC_BASE_URL=https://el-rocoto-waitlist.fly.dev
```

No Twilio keys are set yet, so texts only appear in `flyctl logs`. That's a safe way to try
everything first.

## 4. Twilio toll-free number

A toll-free number avoids the carrier registration fees that regular (10-digit) numbers need, but
it must be **verified** before texts are delivered. Verification is free and usually takes a few
business days.

1. Sign up at <https://www.twilio.com> and upgrade from the trial (a trial can only text numbers
   you've verified yourself).
2. **Phone Numbers → Buy a number**, choose **Toll-free**, with SMS capability.
3. Submit **Toll-free verification** for that number (in the Twilio Console under the number, or
   Messaging → Regulatory Compliance). Use:
   - Business: El Rocoto, website, address, contact
   - Use case: "Restaurant waitlist and reservation notifications"
   - Sample messages: "Hi Rosa, please come to the front of the host stand — your table should be
     ready shortly." and "Your El Rocoto reservation code is 123456. Enter it to confirm your table
     for 4 on Sat, Dec 5 at 7:30 PM."
   - Opt-in: "Guests give their mobile number to the host or on the reservation form to get
     updates about their table."
   - Expected volume: e.g. 1,000–3,000 messages per month
4. From the Console home page, copy the **Account SID** and **Auth Token**.

## 5. Turn on real texts

```powershell
flyctl secrets set TWILIO_ACCOUNT_SID=AC... TWILIO_AUTH_TOKEN=... TWILIO_FROM_NUMBER=+18885550000
```

Setting secrets restarts the app. `flyctl logs` should show `SMS sender: TwilioSender`. Add yourself
to the waitlist with your own phone and tap **Seat**; you should get the "table ready" text.

## 6. Custom domain

```powershell
flyctl certs add waitlist.elrocoto.app
flyctl certs show waitlist.elrocoto.app
```

`certs show` lists the DNS records to add where `elrocoto.app` is managed (usually the company
you bought the domain from). Once they're added and the certificate shows as issued, redeploy with
the domain from `fly.toml`:

```powershell
flyctl deploy
```

Then:

- **Host tablet:** <https://waitlist.elrocoto.app/host?location=gardena> (or `cerritos`).
- **Website button:** link "Reserve a table" to <https://waitlist.elrocoto.app/reserve>.

## 7. Automatic deploys from GitHub

```powershell
flyctl tokens create deploy
```

Copy the token it prints, then save it in the GitHub repo:

```powershell
& 'C:\Program Files\GitHub CLI\gh.exe' secret set FLY_API_TOKEN --repo 1chinousa1/el-rocoto-waitlist
```

(paste the token when asked). From now on, every push to `main` that passes CI deploys by itself.

---

## Day to day

- **Logs:** `flyctl logs` (each text shows as sent, skipped, or failed).
- **Bills:** Fly → Billing; Twilio → Usage. Most of the cost is texts, so that's where to look first.
- **Stop everything:** `flyctl scale count 0` stops the app (the database stays). `flyctl scale count 1`
  starts it again.

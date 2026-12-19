# Hostinger Domain → Google Workspace: Deliverability Setup, Start to End

A manual, step-by-step guide for setting up a domain registered at **Hostinger** to send cold email from **Google Workspace** inboxes, with the lowest bounce and spam rates you can get. It is the hands-on version of Phase 0 in [email-sending-service-plan.md](email-sending-service-plan.md).

Placeholders used throughout:

| Placeholder | Meaning |
|---|---|
| `yourbrand.com` | Your **main** domain (website, normal company email) |
| `getyourbrand.com` | A **sending** domain used only for cold email |
| `mahmud@getyourbrand.com` | A sending inbox |

> **Reality check.** No setup guarantees zero bounces or zero spam. DNS only proves the mail is really from you. **Bounces** come from bad addresses on your list, and **spam placement** comes from your reputation, volume and content. This guide covers all three: DNS (Steps 1–9), inboxes and warmup (Steps 10–12), and list, content and volume rules (Steps 13–15). Do all of them. A perfect 10/10 DNS setup still lands in spam if you send 200 emails a day from a new inbox to an unverified list.

---

## Step 0 — Decide which domain sends the cold email

**Don't send cold email from your main domain** (`yourbrand.com`). If it gets a bad reputation, your invoices, password resets and normal replies go to spam too.

| Option | Use it when | Verdict |
|---|---|---|
| **A. Buy 2–3 secondary domains** (`getyourbrand.com`, `tryyourbrand.com`, `yourbrandhq.com`) | Always, for cold outreach | ✅ **Recommended** |
| B. Use a subdomain (`mail.yourbrand.com`) | You can't buy more domains | ⚠️ Better than the main domain, but Gmail still links it to the main domain's reputation |
| C. Use the main domain | Only for warm email (customers, people who opted in) | ❌ Not for cold |

Buying the extra domains at Hostinger:

1. hPanel → **Domains** → **Get a new domain**. Pick **.com** variants of your brand. Avoid `.xyz`, `.top`, `.click`, `.online` and other cheap TLDs, which start with a poor reputation.
2. Turn on **WHOIS privacy** (free at Hostinger).
3. Buy them **now**. A domain younger than about 2 weeks has almost no reputation, and you'll need the warmup weeks anyway.

**Capacity rule:** about 35 cold emails per inbox per day, 2–3 inboxes per domain. For example, 300 emails/day needs 9 inboxes on 3 domains.

Repeat **Steps 1–12 for every sending domain**.

---

## Step 1 — Find where the domain's DNS is managed

DNS records must be added wherever the domain's **nameservers** point. Adding them anywhere else does nothing.

1. hPanel → **Domains** → click the domain → **DNS / Nameservers**.
2. Check the nameservers:
   - `ns1.dns-parking.com` / `ns2.dns-parking.com` → DNS is at **Hostinger**. Edit records on this page, under **DNS records**. The rest of this guide assumes this.
   - `*.ns.cloudflare.com` → DNS is at **Cloudflare**. Add the same records there instead. Hostinger's DNS page has no effect.
   - Anything else → add the records at that provider.

### How Hostinger's DNS editor works

- **Name / Host**: type only the part before the domain. Use `@` for the domain itself. For DKIM type `google._domainkey`, **not** `google._domainkey.getyourbrand.com`, because Hostinger adds the domain automatically.
- **TTL**: use `3600` (1 hour) while setting up, so mistakes are fixed quickly.
- To change a record, delete it and add the new one (or use the edit pencil, if shown).

---

## Step 2 — Clean out Hostinger's default email records

If the domain ever had **Hostinger Email**, **Titan** or web hosting attached, Hostinger may have added email records that will fight with Google's. On the **DNS records** list, **delete**:

| Type | Name | Value contains | Why delete |
|---|---|---|---|
| MX | `@` | `mx1.hostinger.com`, `mx2.hostinger.com`, `titan.email` | Mail would be delivered to Hostinger, not Gmail |
| TXT | `@` | `v=spf1 include:_spf.mail.hostinger.com ...` | A domain may have **only one** SPF record. Two SPF records = SPF fails |
| CNAME | `hostingermail-a._domainkey`, `hostingermail-b._domainkey`, `hostingermail-c._domainkey` | `...hostinger...` | Unused DKIM keys; harmless but confusing |
| CNAME | `autodiscover`, `autoconfig` | `...hostinger...` | Point mail apps at Hostinger servers |
| TXT | `_dmarc` | anything | You'll add a new one in Step 7. Keep only one |

If you also have a **Hostinger Email plan** for this domain, cancel it or remove the domain from it in hPanel → **Emails**. Otherwise hPanel may re-add the records.

**Keep** the `A` and `CNAME www` records if a website runs on the domain.

> **Why not use Hostinger Email for cold outreach?** It sends from shared IPs with low daily sending caps, has no warmup ecosystem and no Gmail API. It's fine for a small business mailbox, but not for outreach. Use Google Workspace.

---

## Step 3 — Sign up for Google Workspace and verify the domain

Do this once. Add the other sending domains to the same account later.

1. Go to <https://workspace.google.com> → **Get started**. Choose **Business Starter** (enough for sending). Use the first sending domain (`getyourbrand.com`) or your main domain as the primary domain.
2. Google asks you to **verify domain ownership**. Pick **"Add a TXT record"** (the manual method):
   - Copy the value, for example `google-site-verification=abc123...`.
   - In Hostinger, add a record: **Type** `TXT`, **Name** `@`, **Value** the copied text, **TTL** `3600`.
   - Back in Google, click **Verify**. If it fails, wait 15–60 minutes and try again.
3. **Add each extra sending domain** as a **secondary domain** (not a user alias domain): Admin console <https://admin.google.com> → **Account** → **Domains** → **Manage domains** → **Add a domain** → **Secondary domain** → verify it with its own TXT record in the same way.

You can leave the `google-site-verification` TXT records in place. They do no harm, and Google rechecks them occasionally.

---

## Step 4 — MX record (receive mail in Gmail)

Replies, bounces and warmup mail must arrive in Gmail. In Hostinger → **DNS records**, add:

| Type | Name | Points to / Value | Priority | TTL |
|---|---|---|---|---|
| MX | `@` | `smtp.google.com` | `1` | `3600` |

That single record is Google's current setup. (The old 5-record set, `aspmx.l.google.com` and the rest, still works, but you don't need it.) Make sure **no other MX record** remains.

In the Admin console, click **Activate Gmail** for the domain once the MX record is live.

---

## Step 5 — SPF record (who may send for this domain)

| Type | Name | Value | TTL |
|---|---|---|---|
| TXT | `@` | `v=spf1 include:_spf.google.com ~all` | `3600` |

Rules:

- **Exactly one** `v=spf1` record per domain. If you later send from another service too (for example a transactional ESP), merge it into this record: `v=spf1 include:_spf.google.com include:other.com ~all`.
- Keep it under 10 DNS lookups (each `include:` counts). Google's include alone is fine.
- `~all` (soft fail) is the standard with DMARC. `-all` is also fine once everything is verified.

---

## Step 6 — DKIM record (cryptographic signature)

DKIM is the most important record. Without it, Gmail and Yahoo reject or spam-folder mail at any real volume.

1. Admin console → **Apps** → **Google Workspace** → **Gmail** → **Authenticate email**.
2. Pick the domain from the dropdown → **Generate new record**.
   - Key length: **2048**.
   - Prefix selector: keep **`google`**.
3. Google shows a **DNS Host name** (`google._domainkey`) and a long **TXT record value** that starts with `v=DKIM1; k=rsa; p=MIIBIjAN...`.
4. In Hostinger, add:

   | Type | Name | Value | TTL |
   |---|---|---|---|
   | TXT | `google._domainkey` | the full `v=DKIM1; k=rsa; p=...` value, pasted in one piece | `3600` |

   Paste the value exactly as shown, with no line breaks or extra quotes. If Hostinger refuses a value that long, check that you didn't paste extra spaces. As a last resort, generate a **1024-bit** key instead.
5. Wait 1–48 hours (usually under 1 hour), then return to **Authenticate email** and click **Start authentication**. The status must change to **"Authenticating email with DKIM"**.

---

## Step 7 — DMARC record (policy + reports)

Gmail and Yahoo require DMARC from anyone sending in bulk, and it improves placement at any volume.

| Type | Name | Value | TTL |
|---|---|---|---|
| TXT | `_dmarc` | `v=DMARC1; p=none; rua=mailto:dmarc@getyourbrand.com; adkim=r; aspf=r; pct=100` | `3600` |

- `p=none` = monitor only. Start here.
- After **2–4 weeks** of clean reports (SPF and DKIM passing for all your mail), change it to `p=quarantine`. Later you can move to `p=reject`. A strict policy tells receivers that nobody can spoof you, which helps reputation.
- `rua=` is where daily aggregate reports go. Options:
  - **Easiest:** a free report service (Postmark DMARC Digests, EasyDMARC or dmarcian free tiers). They give you an address to paste into `rua=` and send you a readable summary.
  - **An address on the same domain** (`dmarc@getyourbrand.com`): create it as a Google Group or alias so it doesn't use a paid seat.
  - **An address on your main domain** (`dmarc@yourbrand.com`): the **main** domain must then also publish this TXT record, or the reports are dropped:

    | Type | Name (on the main domain's DNS) | Value |
    |---|---|---|
    | TXT | `getyourbrand.com._report._dmarc` | `v=DMARC1` |

---

## Step 8 — Point the website to something real

Anyone who checks out your email will type the domain into a browser. A parked "domain for sale" page or an error looks like spam.

- **Simplest:** redirect the sending domain (and `www`) with a **301** to `https://yourbrand.com`. In hPanel, look under the domain's settings for **Redirect / Forward domain**. If the domain is on a hosting plan, use **Websites → Redirects**. If neither is available, point the nameservers to Cloudflare (free) and use a redirect rule there.
- **Better:** a simple one-page site on the sending domain with your company name, address and a link to the main site.

Also make sure the **main** domain (`yourbrand.com`) itself has SPF, DKIM and DMARC. Recipients and filters look at the brand behind the links in your email.

---

## Step 9 — Verify everything before you send a single email

Wait about 1 hour after the last DNS change, then check.

### 9.1 DNS lookups (Windows PowerShell or cmd)

```powershell
nslookup -type=MX  getyourbrand.com 8.8.8.8
nslookup -type=TXT getyourbrand.com 8.8.8.8
nslookup -type=TXT google._domainkey.getyourbrand.com 8.8.8.8
nslookup -type=TXT _dmarc.getyourbrand.com 8.8.8.8
```

You should see exactly: one MX (`smtp.google.com`), one `v=spf1` TXT, one `v=DKIM1` TXT and one `v=DMARC1` TXT.

### 9.2 Online checkers

- **Google Admin Toolbox CheckMX**: <https://toolbox.googleapps.com/apps/checkmx/>. Enter the domain. Everything should be green.
- **MXToolbox**: <https://mxtoolbox.com/SuperTool.aspx>. Run `mx:`, `spf:`, `dkim:getyourbrand.com:google`, `dmarc:` and `blacklist:` lookups.

### 9.3 Real send tests

1. From the new inbox, send a normal email to <https://www.mail-tester.com>. Aim for **10/10**. Fix every item it lists.
2. Send an email to a personal Gmail address. Open it → **⋮** → **Show original**. All three must say **PASS**:

   ```
   SPF:   PASS with IP ...
   DKIM:  'PASS' with domain getyourbrand.com
   DMARC: 'PASS'
   ```

   If DKIM shows `gappssmtp.com` instead of your domain, Step 6 isn't finished (click **Start authentication**).

---

## Step 10 — Google Postmaster Tools

This shows how Gmail sees your domain: spam rate, reputation and authentication.

1. Go to <https://postmaster.google.com> → **+** → enter `getyourbrand.com`.
2. Google gives a `google-site-verification=...` TXT value. Add it in Hostinger (TXT, `@`). It's a different value from Step 3, and you can have both.
3. Click **Verify**.

The data appears only once you send enough mail to Gmail users (roughly 100+ a day), so it may stay empty during warmup. That's normal.

---

## Step 11 — Set up each inbox like a real person

In Admin console → **Directory** → **Users** → **Add new user**:

- **2–3 users per sending domain.** Each user is one paid seat.
- **Real first and last names** (`mahmud@`, `m.karim@`). Avoid `sales@`, `info@`, `marketing@`, `outreach@`, `noreply@`.
- **Profile photo** of a real person (shows in Gmail next to your emails).
- **Signature**: name, title, company, website (main domain) and one line of address. Plain text, **no images, no more than one link**.
- Turn on **2-Step Verification** for every user (also required if you connect them to SalesPilot over SMTP with an app password).
- In week 1, use each inbox by hand: send and reply to 5–10 normal emails with colleagues and friends.

---

## Step 12 — Warmup (14–21 days, before any cold email)

A brand-new inbox that suddenly sends 50 emails a day to strangers gets flagged at once. Warmup tools exchange mail between thousands of real inboxes, open it, reply to it and pull it out of spam, which builds reputation.

1. Connect every inbox to a warmup tool (Instantly, Smartlead, Lemwarm, Warmup Inbox, MailReach and similar; see §10 of the [plan](email-sending-service-plan.md#10-phase-9--warmup)).
2. Let it run **14–21 days** with no cold email.
3. **Keep warmup running forever**, at a lower volume, alongside cold sending.

Then ramp cold volume per inbox like this:

| Week | Cold emails / inbox / day |
|---|---|
| 1–2 | 0 (warmup only) |
| 3 | 10 |
| 4 | 20 |
| 5 | 30 |
| 6+ | 35–40 **max** (follow-ups included) |

Connect the inboxes to SalesPilot only once the warmup is done. Until the Gmail API integration from the plan is built, the current SMTP sender uses `smtp.gmail.com`, port `587` (STARTTLS), the full email address as the username and a Google **app password** (Google Account → Security → 2-Step Verification → App passwords).

---

## Step 13 — Keep bounces under 2% (list hygiene)

Bounces don't come from DNS. They come from sending to addresses that don't exist. A hard-bounce rate above about **2%** damages the inbox fast; aim for **under 1%**.

1. **Verify every address before it enters a campaign** (SalesPilot already has Reacher/Hunter verification). Send only to **"valid"**.
2. **Catch-all / "accept-all" domains**: can't be verified. Send to them only in small numbers, or skip them.
3. **Drop "risky", "unknown", disposable and role addresses** (`info@`, `support@`, `admin@`, `hr@`).
4. **Never buy or scrape bulk lists.** They're full of dead addresses and spam traps.
5. **Re-verify** any list older than about 30 days. People change jobs, and addresses die.
6. **Stop on first hard bounce** and add the address to the suppression list for good.
7. If an inbox goes above 3% bounces in a day, **pause it** and check the list source.

---

## Step 14 — Stay out of spam (content and sending rules)

### Content

- **Plain text** emails. No images, no attachments, no HTML templates, no tracking pixel (open tracking **off**).
- **No links in the first email** if you can avoid it. Never more than one link. Never use URL shorteners (`bit.ly` and the like).
- **Short**: 50–125 words. One clear, low-friction question at the end ("Worth a quick chat?").
- **Personalize** the first line for real (their company, a recent post, their role). Vary wording across emails with spintax or AI variations, so 300 identical emails don't go out.
- Avoid spammy wording and formatting: "free", "guarantee", "100%", "act now", `$$$`, ALL CAPS, many exclamation marks.
- Subject lines: short, lowercase-ish, no clickbait or fake "Re:"/"Fwd:".
- Include a plain opt-out line ("Not relevant? Just reply 'no' and I won't email again"), **plus** the `List-Unsubscribe` and `List-Unsubscribe-Post` headers (plan Phase 3). Gmail and Yahoo require one-click unsubscribe for bulk senders.

### Sending behaviour

- Respect the ramp-up table in Step 12. Never exceed **40 cold emails per inbox per day**, even though Gmail allows 2,000.
- **Random gaps** between sends (for example 2–8 minutes), only on weekdays during business hours in the recipient's time zone.
- **Rotate inboxes** across a campaign rather than sending everything from one.
- **3–4 steps max** in a sequence. Stop the sequence on any reply, bounce or unsubscribe.
- Spam-complaint rate must stay **under 0.3%** (Google's hard limit). Aim for **under 0.1%**. Targeting the right people is what keeps it low.
- Answer replies fast. Real conversations are the strongest positive signal there is.

---

## Step 15 — Monitor every week

| What | Where | Healthy | Action if not |
|---|---|---|---|
| Hard-bounce rate | SalesPilot campaign stats | < 1% | > 2%: pause, re-verify the list |
| Spam-complaint rate | Google Postmaster Tools | < 0.1% | > 0.3%: stop the domain, review targeting and copy |
| Domain reputation | Postmaster Tools | High / Medium | Low/Bad: stop cold sending, warmup only for 2–3 weeks |
| SPF / DKIM / DMARC | Postmaster → Authentication, MXToolbox | 100% pass | Recheck Steps 4–7 |
| Blacklists | MXToolbox blacklist check | Not listed | Find the cause, then request delisting |
| Reply rate | SalesPilot | > 2–3% | Low replies usually mean spam placement or a bad offer |
| Inbox placement | Warmup tool or a seed test (GlockApps and similar) | > 80% inbox | Lower volume, fix content |

If a domain gets burned anyway: stop cold sending on it, keep warmup on, and move its campaigns to the spare domain. This is why you bought 2–3.

---

## Final checklist (per sending domain)

- [ ] Secondary domain (not the main one), `.com`, WHOIS privacy on, 2+ weeks old
- [ ] Nameservers checked: records added where the DNS is actually served
- [ ] Old Hostinger/Titan MX, SPF and autodiscover records removed
- [ ] Domain verified in Google Workspace and added as a **secondary domain**
- [ ] One MX: `smtp.google.com`, priority 1
- [ ] One SPF: `v=spf1 include:_spf.google.com ~all`
- [ ] DKIM 2048-bit `google._domainkey` added and **"Authenticating email"** shown in Admin
- [ ] DMARC `_dmarc` with `p=none` and a working `rua` (plan to move to `quarantine` later)
- [ ] Domain redirects (301) to the main website, or shows a real page
- [ ] CheckMX all green, MXToolbox clean, mail-tester **10/10**, Gmail "Show original" = SPF/DKIM/DMARC **PASS**
- [ ] Postmaster Tools verified
- [ ] 2–3 users with real names, photos, plain signatures, 2-Step Verification
- [ ] Warmup running 14–21 days before any cold email, and staying on afterwards
- [ ] Lists verified, only "valid" addresses, no role or bought addresses
- [ ] Plain-text copy, ≤ 1 link, opt-out line + `List-Unsubscribe` headers, open tracking off
- [ ] Ramp-up schedule followed, max 35–40 cold emails/inbox/day

---

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| Google can't verify the domain | DNS is served elsewhere (e.g. Cloudflare), or not propagated yet | Check Step 1. Wait up to 1 hour, then retry |
| Emails to the domain don't arrive in Gmail | Old Hostinger MX still present, or Gmail not activated | Delete every MX except `smtp.google.com`. Click **Activate Gmail** in Admin |
| SPF "PermError" / "multiple records" | Two `v=spf1` TXT records (Hostinger's + Google's) | Merge them into one record |
| DKIM stays "not authenticating" | Record not propagated, wrong host name (`google._domainkey.getyourbrand.com.getyourbrand.com`), or the value broken by spaces or quotes | Check with `nslookup` (Step 9.1), fix the name, re-paste the value, then click **Start authentication** again |
| "Show original" shows DKIM for `gappssmtp.com` | DKIM not started for your domain | Finish Step 6 |
| DMARC fails although SPF and DKIM pass | Sending through a tool whose domain doesn't match your From domain | Set up DKIM for that tool on your domain, so it aligns |
| DMARC reports never arrive | `rua` points to another domain without the `_report._dmarc` record | Add the record from Step 7, or use an address on the same domain |
| mail-tester score below 10 | Listed in the report: missing records, blacklisted link, HTML issues | Fix each item. Test again with the same plain-text email you'll actually send |
| Good DNS but still lands in spam | New domain/inbox, too much volume, bad list or spammy content | Steps 12–14: more warmup, lower volume, verify the list, simplify the copy |

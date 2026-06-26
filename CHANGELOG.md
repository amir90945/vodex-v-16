## 3.13.2 - Railway Main Runtime Fix

- Telegram bootstrap now retries indefinitely on temporary DNS/network errors instead of terminating `main.py` on the first failure.
- Railway rolling deployments no longer fail on the shared single-process lock; local/server installs can still use the lock.
- Docker healthcheck accepts a live `main.py` process while Telegram initialization is retrying.
- Railway variables tolerate quotes and accidental `KEY=value` pastes in the value field.
- Missing optional channel IDs no longer stop the whole bot; channel-only features remain unavailable until configured.
- Brand names may contain Persian/Unicode printable text.

## 3.13.1 - Railway Docker Build Fix

- Fixed Docker build failure when `scripts/docker-entrypoint.sh` is missing from a GitHub upload.
- Docker now creates a safe fallback entrypoint automatically.
- Healthcheck no longer depends on a nested script file.
- Preserved Railway volume permission repair and privilege dropping with gosu.

# 3.13.0 — Economic Calendar, API Doctor & Simplified UX

- Added a keyless weekly economic calendar with primary/fallback endpoints, 30-minute cache and stale-cache resilience.
- Added public-safe today/tomorrow/week views that expose only event time, currency, title and impact.
- Added an admin-only calendar workspace with Actual/Forecast/Previous, event-level gold and EUR/USD scenarios, checkbox selection and public/VIP/both publishing.
- Added real provider connectivity tests with sanitized, human-readable errors for Alpha Vantage, Twelve Data, FRED, EIA, World Bank, SEC and the economic calendar.
- Added API-key normalization and environment aliases for common Railway variable names and pasted KEY=value formats.
- Preserved the last valid provider snapshot when a source is temporarily unavailable and added no-key quote fallbacks for XAU/USD and EUR/USD.
- Replaced the multi-category public Command Center with direct primary actions plus one predictable “More” page.
- Migrated the database to Schema 15 and added regression tests; 181 tests pass.

# 3.12.0 — Command Center UI/UX Redesign

- Replaced the crowded user home menu with a personalized command center, four clear service categories and high-frequency quick actions.
- Added contextual category pages for trading, education, rewards and account services while keeping every existing user feature reachable.
- Rebuilt the admin root as six operational centers with permission-aware navigation and live badges for signals, payments, tickets and approvals.
- Added personalized user status summaries and actionable admin workload counters directly on the landing screens.
- Added quick commands: `/menu`, `/signals`, `/prices`, `/account` and `/support`.
- Redesigned the Telegram Mini App as a responsive market command-center launcher with Telegram theme integration.
- Preserved database schema 14 and all existing business data, callbacks and operational flows.
- Added dedicated UI navigation regression tests.
- Full suite: 177 passing tests; 193 registered handlers.

# 3.11.0 — Admin-gated News, Stock Prices & User Signal Portal

- Restricted detailed news, macro data and gold/EURUSD scenarios to market-intelligence admins; regular users only receive safe headlines.
- Added admin tick-selection for important news with public, VIP or dual-channel publishing.
- Added independent admin review/publish controls for gold and EUR/USD scenarios.
- Added searchable global stock quotes through Alpha Vantage and kept user-facing EIA oil/energy prices.
- Added a current-cycle user signal portal with public/VIP access filtering, taken/skipped choices and personal performance summaries.
- Added safe signal-number cycles: visible numbers can restart from #1 while globally unique internal ids and archived records are preserved.
- Added signal archive, user choice ledger and automatic cancellation of pending schedules during a cycle reset.
- Upgraded the database to schema 14.
- Full suite: 173 passing tests; 186 registered handlers.

# 3.10.0 — Global Market Intelligence & Admin-approved Morning Brief

- Added a user-facing global news/economy center with gold and EUR/USD scenario analysis, macro data, energy prices and SEC filing context.
- Added optional integrations for Alpha Vantage news/sentiment, Twelve Data XAU/USD and EUR/USD quotes, FRED macro series and EIA WTI/Brent data.
- Added no-key World Bank indicators and SEC EDGAR company-filing context with a configurable fair-access User-Agent.
- Added an explainable, bounded probability model for bullish/neutral/bearish scenarios; outputs are explicitly non-guaranteed and not investment advice.
- Added a timezone-aware morning report generator that always creates an admin-review draft and never publishes without approval.
- Added in-bot admin controls for regenerate, reject, approve/publish, destination, morning time and provider status.
- Added provider isolation, caching and secret-safe error storage so one failed API cannot disable the full report or leak API keys.
- Upgraded the database to schema 13 while preserving existing records.
- Full suite: 166 passing tests; 171 registered handlers.

# 3.9.2 — Searchable Crypto Market Prices

- Added a dedicated cryptocurrency section under the market-price menu.
- Added search by Persian name, English name or ticker symbol.
- Added keyless CoinGecko search/market data with Binance public-market fallback.
- Added popular-asset shortcuts, 24h change/high/low, volume, market cap, rank and update time.
- Added bounded caches, rate limiting, input validation and seven crypto regression tests.
- Full suite: 155 passing tests.

# 3.9.1 — Main/Railway Startup Fix

- Flat deployable ZIP with `main.py` at archive root.
- Clear startup diagnostics for missing Telegram variables.
- Railway volume ownership repair through a privilege-dropping Docker entrypoint.
- Added tzdata and ca-certificates to the runtime image.
- Added compatibility aliases and flexible admin-ID parsing.

# 3.9.0 — Channel Control Center, Scheduling & Mandatory Join

- Added a unified in-bot channel management center for public and VIP channel health, member counts, recent delivery, open signals and failed deliveries.
- Added a paginated active-signal board with channel filters and direct access to each signal management panel.
- Added final signal preview, immediate publish and timezone-aware scheduled publishing with queue cancellation and bounded retry.
- Added one live status message per signal and one automatically refreshed pinned active-signal board per channel.
- Added mandatory public-channel membership with an admin-managed t.me join link and cached membership verification.
- Added TP6-TP10 lifecycle support, duplicate/regressive status prevention, edit revalidation, signal-image rebuild and mutually exclusive performance statistics.
- Upgraded the database to schema 12 while preserving existing records.
- Full suite: 146 passing tests.

# 3.8.1 — Signal Reference & Reply-linked Results

- Added a stable visible signal identifier such as `#1` to every newly published signal caption.
- Added the same identifier directly to the generated signal image.
- Reserved the signal ID before publication so the original post and all later lifecycle updates always use the same reference.
- Published lifecycle, edit, tracker and final-result messages as Telegram replies to the original signal message in each destination channel.
- Added direct channel-reply status control: admins can reply to the original signal with `TP1`, `استاپ`, `ریسک فری`, `ورود`, `بستن بخشی`, `بستن دستی`, `ورود نداد` or `لغو`.
- Added strict parsing so ordinary channel discussion cannot accidentally change a signal status.
- Added delivery-based signal lookup and regression coverage for identifiers, Persian/English status aliases and reply linkage.
- Full suite: 137 passing tests.

# 3.8.0 — User Intelligence Database & Complete Admin Export

- Upgraded the canonical JSON database to schema 11 with user profiles, a detailed points ledger and a bounded user activity ledger.
- Added automatic multi-segment user classification for lifecycle, VIP state, purchase frequency, customer value, education purchases, points usage, referrals and support activity.
- Added lifetime VIP purchase and renewal counts, VIP/education spend, total customer value, points received, points spent and all-time activity aggregates.
- Added automatic activity capture for user callbacks, commands and message types without storing message text.
- Added domain activity records for VIP activation/renewal/approval, education orders, referrals, missions, rewards and points changes.
- Added an in-bot export center with master users CSV, activity CSV, points ledger CSV, transaction CSV and a complete user-focused ZIP/JSON export.
- Enhanced admin user profiles and user «حساب من» pages with category, renewal, points-ledger and activity statistics.
- Added safe legacy balance reconciliation without duplicate points ledger entries.
- Added five regression tests; the full suite now contains 123 passing tests.

# 3.7.0 — User Account & Real Admin Dashboard

- Added a complete «حساب من» center for users with profile, registration/last activity, VIP state and remaining days, order history, approved spend, education access, points, rank, league, rewards, referrals, missions, tickets and price alerts.
- Added dedicated account pages for VIP purchases, purchased education, points/rewards and support/activity, with direct navigation to the related operational sections.
- Replaced the simple admin counter page with a six-part real management dashboard: overview, sales, users, support, signals and system health.
- Added today/7-day/30-day/all-time revenue analytics for VIP and paid education, pending-payment totals, conversion rate and repeat-buyer rate.
- Added new/active-user analytics, active/expiring/expired VIP counts, stale ticket detection, campaign delivery metrics, signal win rate and registered profit/loss totals.
- Added system-health indicators for pending two-step approvals, admin activity, delegated admins, database schema, active discount stock and backup status.
- Fixed the dashboard ticket counter to use the canonical `tickets` database section instead of the obsolete `support_tickets` key.
- Added a dedicated analytics module with legacy-safe normalization and four regression tests. The full suite now contains 118 passing tests.

# 3.6.1 — Main Entry Fix

- افزودن فایل ورودی استاندارد `main.py` برای Railway، Docker، Systemd و اجرای محلی.
- افزودن `railway.toml` با فرمان `python main.py`.
- افزودن `Procfile` برای سرویس‌های مبتنی بر Worker.
- یکپارچه‌سازی Docker و Systemd روی ورودی `main.py`.
- افزودن تست جلوگیری از حذف یا خراب‌شدن ورودی اصلی برنامه.

## 3.6.0
- Added a complete signal lifecycle: entry hit, TP1-TP5, breakeven, partial/manual close, no-entry, stop, cancellation and automatic final-target completion.
- Added signal edits with immutable history, channel-message refresh, detailed performance metrics, automatic price tracking and analyst ranking.
- Added full per-user CRM with notes, tags, assigned follow-ups, VIP/education purchase history, tickets, rewards and referral summary.
- Added in-bot management automation for smart-renewal reminders, configurable discount gifts, early-renewal bonus days, inactive-user campaigns, pending-payment alerts and high-point rewards.
- Added per-operation two-admin approval with configurable 15/30/60-minute expiry and self-approval prevention.
- Added admin shift schedules, overnight-shift support, shift-aware delegated access/notifications and daily action counts.
- Added in-bot backups, downloads, validated restore and automatic pre-restore safety backups.
- Split education into free and paid lessons with per-lesson pricing, card-payment instructions, receipt review and permanent per-lesson access.
- Expanded delegated-admin permissions from 22 to 29 independent permissions.
- Added schema version 10 migration and eight management-suite regression tests; 112 tests across 10 files pass.

## 3.5.2
- Expanded delegated-admin access control from two permissions to 22 independent admin-panel permissions.
- Added independent permissions for signal publishing, signal results, payments, VIP settings, discounts, education, contest management, contest statistics, missions, VIP extensions, reward requests, dashboard, logs, leaderboard, tickets, FAQ, users/private-channel access, broadcasts, user rewards, reward-point settings, CSV exports and admin management.
- Added per-permission toggles plus grant-all and revoke-all actions in the admin-management screen.
- Delegated admins with admin-management permission can add and manage other delegated admins, but cannot edit or remove themselves.
- Protected every internal callback and conversation step with its matching permission instead of relying only on hidden menu buttons.
- Routed payment, ticket, reward, discount-stock and contest notifications to delegated admins holding the corresponding permission.
- Added regression coverage for the full permission matrix, menu isolation, bulk permission changes, notification routing and callback-data limits.

## 3.5.1
- Added restartable per-channel signal aggregates without deleting historical signal records.
- Added publishing options for all-time, 7-day and 30-day signal aggregate reports for public and private channels.
- Added reopening/re-registering a completed signal result while preserving its previous result history.
- Added timed private-channel access from the user-management profile with fresh one-use invite links.
- Added manual private-channel removal using the existing durable Telegram removal/retry workflow.
- Added regression tests for signal-result restart, rolling report periods and aggregate-baseline restart.

## 3.5.0
- Added role-based limited administrators managed directly by the primary admin using numeric Telegram user IDs.
- Added independent permissions for signal publishing/result management and education management.
- Limited administrators see only the sections explicitly granted to them and cannot access other admin callbacks, including through old buttons.
- Added in-bot admin listing, permission toggles, editing and complete access removal.
- Added schema version 9 migration for persistent delegated-admin permissions without deleting existing data.
- Added regression tests for permission isolation, primary-admin protection and access revocation.

## 3.4.0
- Added a persistent "My Rewards" ledger for discounts, contest prizes, store rewards and admin-delivered prizes.
- Added admin reward browsing and configurable point costs for every reward-shop item.
- Added complete signal outcome tracking (target, stop, cancelled), per-channel statistics and channel report publishing.
- Signal creation now asks the admin for timeframe, analysis, volatility, strategy, confidence and notes; all values render dynamically in the image.
- Added personal price alerts for Iranian dollar, Tether and 18K gold with automatic background checks.
- Added a Tether-to-toman converter using the current market snapshot.
- Added admin user search/profile, point adjustments with reasons, temporary/permanent bans, segmented broadcasts and CSV exports.
- Added random discount-code distribution to a selected number of unique registered users from a chosen discount tier.
- Signal statistics now count actual successful channel deliveries when a multi-channel send partially fails.
- Expanded the admin dashboard with reward, alert, ticket, ban and open-signal metrics.
- Added database schema migration and regression tests for all new data structures and workflows.

## 3.3.3
- Added Iran market prices for free-market dollar, Tether in toman, and 18K gold per gram.
- Uses optional BrsApi exact data when BRS_API_KEY is configured.
- Works without any API key using public Nobitex/Wallex Tether feeds plus global gold pricing.
- Added 60-second in-memory caching, persistent stale-cache fallback, refresh controls, source labels, and estimate warnings.
- Added automated parser, fallback, cache, and invalid-key regression tests.

## 3.3.2
- Rebuilt the signal image theme to match the approved cinematic purple-blue tornado reference.
- Dynamic BUY/SELL direction, symbol, entry, stop-loss, up to 10 take-profits, risk, market chart, momentum, date/time, timeframe, trend, analysis, volatility, strategy, confidence and notes are now rendered into the image.
- BUY charts render upward in cyan/green and SELL charts render downward in red.
- Added the approved theme asset to the deployment package and refreshed preview images.

## 3.3.1
- Fixed stale/expired inline-button behavior across user and admin flows.
- Back buttons now terminate active conversations instead of leaving hidden states behind.
- Enabled safe re-entry for every conversation flow.
- Added automatic recovery for old callback buttons by reopening the nearest live menu.
- Added regression tests for re-entry, back navigation and stale-button recovery.

## 3.3.0
- Rebuilt discount management around five fixed tiers: 10%, 20%, 30%, 40% and 50%.
- Added one-time initial stock generation with five secure codes per tier and admin-confirmed five-code refills.
- Added discount assignment by numeric Telegram ID or registered username.
- Reward-shop discount prizes now allocate and deliver a matching code automatically, with safe fallback generation when a tier is empty.
- Prevented unassigned stock codes from being redeemed and added stock/issuance history plus low-stock admin warnings.
- Added regression tests for stock initialization, restart behavior, refill, assignment, username resolution and reward fallback.

## 3.2.9
- Added a complete in-bot support ticket system; users open and reply to tickets and admins answer, close or reopen them from the admin panel.
- Added admin management for frequently asked questions, including adding and deleting FAQ entries with stable IDs.
- Added configurable contest rewards for price, chart and candle contests; each active contest stores a snapshot of its reward settings.
- Migrated legacy FAQ and ticket records into schema version 6 without data loss.
- Made SUPPORT_USERNAME optional because support is now handled inside the bot.
- Added regression tests for tickets, FAQ administration, migration and custom contest scoring.

## 3.2.8
- Moved signal image creation to a bounded dedicated ThreadPool so Telegram's event loop stays responsive during Pillow rendering.
- Added IMAGE_RENDER_CONCURRENCY configuration with a safe range of 1-4 workers.
- Corrected README installation commands to match the exact final ZIP and directory names.
- Removed pytest, Ruff, Python bytecode caches and the unused pre-filled signal template from the production package.
- Added a regression test proving image creation runs outside the main thread.

## 3.2.7
- Rebuilt signal image generation from scratch using a procedural cinematic tornado theme instead of a pre-filled template.
- Fixed SELL chart direction, dynamic footer/layout height, target overflow, and placeholder/template bleed-through.
- Cleared Ruff issues and refreshed BUY/SELL preview assets.

## 3.2.6
- Integrated the approved cinematic tornado trading-signal artwork as the default signal template.
- Signal images now fill the approved storm design with dynamic side, symbol, entry, stop loss, take profits, risk and handle values.
- Updated BUY and SELL preview images to match the new default template.

## 3.2.5
- Rebuilt the signal-image theme from scratch with a stronger tornado/chaos visual identity.
- Added multiple purple-blue storm vortex elements behind the content.
- Reworked the full layout for symbol, entry, stop loss, risk and stacked TP rows.
- Refreshed BUY and SELL preview assets.

## 3.2.4
- Reworked the signal image background into a visible purple-blue tornado / chaos scene behind the content.
- Increased storm energy in the backdrop while preserving readability of text and pricing cards.
- Refreshed BUY and SELL preview assets.

## 3.2.3
- Replaced the weather-like signal background with a cleaner premium trading-style theme.
- Removed storm-style motifs from the background and switched to a modern abstract market look.
- Updated BUY and SELL preview assets.

## 3.2.2
- Full signal-image theme redesign with a storm-inspired visual system.
- Added wind and storm motifs as part of the core design language, not just small icons.
- Refreshed BUY and SELL preview assets.


## 3.2.1
- Updated signal image design to include wind and storm symbols in the generated artwork.
- Refreshed preview images for BUY and SELL signal cards.

# Changelog

## 3.2.0 — 2026-06-23

- توقف امن Startup در دیتابیس خراب یا ساختار ناسازگار؛ بدون Reset خودکار
- Sanitization کامل خطاهای Preflight و جلوگیری از افشای Token
- اصلاح دکمه بازگشت Conversationهای ماشین‌حساب، سیگنال و تنظیمات VIP
- تأیید تراکنشی VIP پس از ساخت موفق لینک ورود
- قفل هم‌زمانی تأیید سفارش و بازیابی Claimهای نیمه‌تمام
- ثبت و لغو لینک دعوت موقت عملیات Crashشده
- Retry و Backoff اعلان سفارش به ادمین و نتیجه به کاربر
- صفحه‌بندی سفارش‌های معلق و نمایش مجدد تصویر فیش
- تمدید تراکنشی VIP با Unban و لینک تازه
- حفظ تمدید هم‌زمان در Finalize سفارش
- اعتبارسنجی سخت‌گیرانه ساختار دیتابیس و سفارش‌ها
- ترتیب یکتا و سخت‌گیرانه TPها برای BUY/SELL
- پشتیبانی کامل نماد ۲۴کاراکتری بدون Ellipsis در تصویر
- محدودیت ورودی‌های افراطی ماشین‌حساب و Risk
- Retry امن اعلان پایان مسابقات و Prune تاریخچه
- Heartbeat واقعی برای Docker Healthcheck
- سخت‌سازی Systemd و Read-only شدن سورس و Secret برای User سرویس
- حذف Username ثابت از WebApp
- افزایش تست‌ها به ۶۴ سناریو

## 3.1.0 — 2026-06-23

- رفع خطای اعشاری ماشین‌حساب با Decimal
- Retry پایدار و مرحله‌ای حذف VIP منقضی
- ساخت لینک ورود تازه و Unban هنگام تمدید دستی
- مهاجرت داده‌های نسخه‌های قدیمی
- بازطراحی تصویر سیگنال و محدودیت قالب قیمت
- مسابقات زمان‌بندی‌شده و مأموریت دستی
- Docker Named Volume، Systemd و بکاپ Timer
- افزایش تست‌ها به ۴۳ سناریو

## 3.0.1 — 2026-06-23

- بازطراحی تصویر سیگنال براساس نماد واقعی و BUY/SELL
- افزودن نماد دستی بروکر
- اعتبارسنجی جهت Entry، TP و SL

## 3.0.0 — 2026-06-23

- بازسازی جریان اجرا و استقرار
- یکپارچه‌سازی هسته VIP، مسابقات، جوایز و Referral
- افزودن Docker، Systemd، WebApp، تست و Preflight

STOCKMASTER - MULTI-BUSINESS INVENTORY PLATFORM
================================================

WHAT THIS VERSION DOES
- Multiple independent businesses can register on one StockMaster website.
- Each business has its own owner login and private inventory, sales, restock records and reports.
- Business owners can add products, record sales, restock and view reports.
- The Record Sale page supports searchable product tiles and multi-item checkout in one submission. Stock is validated for every item before any sale is saved, and stock deductions are committed together.
- Reports include daily, monthly and selectable annual summaries, with a January-to-December annual breakdown.
- Owners can create staff accounts. Staff can work with inventory and sales but cannot edit products or business settings.
- Business profile settings are available to owners.
- A separate platform-admin page lists businesses and allows the platform administrator to activate/suspend accounts.
- SQLite database is created automatically on first start.

IMPORTANT LIMITATIONS
- This is a working multi-tenant starter system, not yet a fully production-hardened commercial SaaS.
- M-Pesa Daraja payments and automated paid subscription billing are NOT integrated in this version. The business plan field is currently a placeholder. Integrate and test payment callbacks before charging customers.
- Before public launch, configure a strong SECRET_KEY and PLATFORM_ADMIN_PASSWORD, use HTTPS, add CSRF protection, backups, logging, rate limiting and a production database such as PostgreSQL.
- Do not use Flask's development server for a public deployment.
- This ZIP starts with a new database. It does not automatically import records from an older single-business StockMaster database. Back up and migrate old data deliberately before using it.

WINDOWS SETUP (POWERSHELL)
1. Extract this ZIP to a folder, for example Desktop\StockMaster_SaaS.
2. Open that folder in VS Code.
3. Open Terminal > New Terminal.
4. Run these commands one at a time:

   python -m venv venv
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python app.py

5. Open http://127.0.0.1:5000 in your browser.
6. Select "Register your business" and create the first business owner account.
7. Open a private/incognito browser window to register a second test business. Confirm that its products and sales are separate.

IF POWERSHELL DOES NOT ACTIVATE THE ENVIRONMENT
You can run the virtual environment's Python directly:
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   .\venv\Scripts\python.exe app.py

PLATFORM ADMIN (OPTIONAL)
Set these environment variables before starting the app. Example for the current PowerShell window:
   $env:PLATFORM_ADMIN_PASSWORD = "replace-with-a-long-private-password"
   $env:SECRET_KEY = "replace-with-a-long-random-secret"
   python app.py
Then visit http://127.0.0.1:5000/platform-admin
The platform admin password is separate from business owner accounts. Do not share it.

DATABASE
The database file is database.db in the project folder. Stop the app and make a backup copy before moving or editing it.

PROJECT FILES
app.py                 Flask application and tenant isolation
requirements.txt       Python packages
templates/             HTML pages
static/css/style.css   Styling
static/js/script.js   Browser-side helpers

COMMERCIAL LAUNCH CHECKLIST
[ ] Deploy to a reliable hosting provider with HTTPS and a custom domain.
[ ] Move from SQLite to PostgreSQL for concurrent business use.
[ ] Add CSRF protection, password reset, email verification and login rate limits.
[ ] Integrate M-Pesa Daraja STK Push and verify callbacks server-side.
[ ] Implement subscription plans, expiry rules, receipts and payment reconciliation.
[ ] Add automated backups, monitoring, privacy policy and terms of service.
[ ] Test tenant isolation and access permissions before inviting real businesses.

PRINTABLE SALES RECEIPTS
- After completing a sale, StockMaster opens a printable receipt automatically.
- The receipt displays the business name, location and phone from Business Settings.
- It includes receipt number, date, cashier, payment method, all products in the transaction, quantities and total amount.
- Use the Print receipt button or the browser print dialog to print or save as PDF.
- Receipts can also be reprinted from Sales History.
- Existing sales remain intact; older sales without a transaction reference print as individual receipts.

Before printing, set the correct business name, phone and location under Business Settings.

OFFLINE POS FUNCTIONALITY
- StockMaster registers a service worker and caches the POS offline shell and required front-end assets.
- While online, open Record Sale so this device can save the business product catalogue and latest stock quantities locally.
- If the internet connection drops, the current POS page continues working. If refreshed while offline, the service worker opens the saved Offline POS screen.
- Cash and M-Pesa sales can be queued locally in the browser's IndexedDB. An offline receipt can be printed immediately and is marked PENDING SERVER SYNC.
- When the device reconnects, queued sales are sent to the server automatically. The server validates current stock, records the complete sale in one database transaction, deducts stock, and uses a unique client sale ID to prevent duplicate synchronization.
- If server stock is no longer sufficient, the queued sale is retained and marked as needing attention; it is NOT silently posted or allowed to create negative stock.
- Offline mode is device- and browser-specific. It does not synchronize between devices until the device reconnects. Use HTTPS in production (localhost is supported for development).
- Product catalogue and stock shown offline are the last synchronized snapshot and can be stale. Avoid using multiple offline devices to sell the same limited stock. Reconcile any stock conflicts after reconnecting.
- Do not clear browser site data while unsynchronized sales are pending. Doing so can permanently delete the local queue.
- For security, each cashier should use their own trusted device/browser profile. Do not use public/shared computers for offline POS.

OFFLINE MODE NOTES FOR OPERATORS
1. Sign in while connected to the internet.
2. Open Record Sale and wait for the online status message. This downloads the latest catalogue to this browser/device.
3. Keep the browser profile and device available for offline selling; the offline queue is stored in this browser's local IndexedDB.
4. When disconnected, continue from the open Record Sale page or refresh it to use the Offline POS fallback.
5. Print the offline receipt. It is clearly marked pending synchronization until the server accepts the sale.
6. Reconnect and leave StockMaster open. Pending transactions will synchronize automatically. Check the status message for any stock conflict that needs attention.

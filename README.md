# x-poster

CLI-first X/Twitter poster built with Camoufox and scaffolded with `uv`.

## What This Does

`x-poster` opens X in a persistent Camoufox browser profile, imports your X cookies from a browser export, and posts through the normal X web composer.

Important behavior:

- The Camoufox profile is stored in `.camoufox-profile/`.
- `import-cookies` accepts Netscape cookie exports and common JSON cookie exports.
- `__cf_bm` is ignored during import even if it exists in the cookie file.
- The last cookie export path is stored in `.camoufox-profile/cookie-source.json`.
- After one import, every `post` refreshes cookies from that same export file before posting.

## Setup

Install `uv` if you do not already have it.

Linux/macOS:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

After installing on Windows, close and reopen PowerShell so `uv` is available on `PATH`. Then check:

```powershell
uv --version
```

Install project dependencies:

```bash
uv sync
```

Download the Camoufox browser:

```bash
uv run python -m camoufox fetch
```

Check the CLI:

```bash
uv run x-poster --help
```

Windows users can run the same `uv` commands from PowerShell:

```powershell
uv sync
uv run python -m camoufox fetch
uv run x-poster --help
```

## Export Cookies From Your Normal Browser

Use a browser where your X account is already logged in and can post normally.

Recommended extension:

- Chrome/Brave/Edge: `Get cookies.txt LOCALLY`
- Firefox: `cookies.txt` or another extension that exports in Netscape `cookies.txt` format

Steps:

1. Open your normal browser.
2. Install the cookie export extension.
3. Go to `https://x.com/home`.
4. Confirm you are logged in and can manually post from that browser.
5. Click the cookie export extension.
6. Export cookies for the current site/domain.
7. Save the file somewhere in this project, for example `cookies.txt`.

On Windows, put `cookies.txt` in the project folder before running the commands below. If the file is somewhere else, pass the full path:

```powershell
uv run x-poster --locale en-IN import-cookies "C:\Users\you\Downloads\cookies.txt"
```

The exported file should look like Netscape format:

```text
# Netscape HTTP Cookie File
.x.com  TRUE  /  TRUE  1800000000  auth_token  ...
.x.com  TRUE  /  TRUE  1800000000  ct0         ...
```

Do not paste cookie files into chats or logs. They contain live account session tokens.


## Post

Post text. The browser stays open for 10 seconds after submitting by default:

```bash
uv run x-poster --locale en-IN post "hello from camoufox"
```

Because you imported cookies earlier, `post` automatically refreshes cookies from the remembered `cookies.txt` before posting.

Keep the browser open longer after posting:

```bash
uv run x-poster --locale en-IN post "hello from camoufox" --wait-after 20
```

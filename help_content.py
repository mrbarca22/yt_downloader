"""
help_content.py - In-app guide, tooltips, and Settings hints for YT Downloader GUI (English).
"""
from __future__ import annotations

TOOLTIPS: dict[str, str] = {
    "url_input": "Paste a media URL supported by yt-dlp and press Enter or click Download.",
    "paste_btn": "Paste the URL currently in your clipboard.",
    "batch_btn": "Paste multiple URLs at once or import a .txt file with one URL per line.",
    "fetch_btn": "Load video/playlist title, thumbnail, duration, available qualities, and playlist checklist without downloading.",
    "add_btn": "Add the current URL to the parallel download queue.",
    "help_btn": "Open the complete user guide, Proxy/Cookies tutorials, and troubleshooting.",
    "settings_btn": "Open Settings (Language, Theme, Proxy, Cookies, Speed Limit, File Naming, ffmpeg).",
    "update_btn": "Upgrade yt-dlp to the latest version using pip.",
    "quality_cb": "Maximum video resolution to download (Best Available picks the highest quality). Used only when Format is set to Auto.",
    "format_cb": "Optional exact format from Fetch Info; an exact format wins over Quality, so choose Auto to use the Quality setting.",
    "schedule_btn": "Schedule the next download once at a date/time or inside a repeating daily window. The app must stay open or minimized.",
    "audio_fmt_cb": "Output audio format when 'Audio Only' is checked (requires ffmpeg).",
    "items_input": "Optional playlist item range, e.g. '1-5,8,10-12'. Leave empty for all items.",
    "workers_spin": "Number of simultaneous downloads running in parallel (1–8).",
    "custom_name": "Optional custom filename for a single video (without extension). Overrides the default title.",
    "audio_chk": "Extract audio track only (MP3 / M4A / OPUS) instead of downloading video.",
    "playlist_chk": "Download the full playlist instead of just the single video in the link.",
    "thumb_chk": "Save the video cover image as a separate .jpg file next to the download.",
    "embed_chk": "Embed the cover thumbnail directly inside the MP4/MP3 media file (requires ffmpeg).",
    "sub_en_chk": "Download English subtitles (.srt).",
    "sub_fa_chk": "Download Persian subtitles (.srt). Note: YouTube may rate-limit (HTTP 429) auto-translated FA captions on VPNs.",
    "sb_chk": "SponsorBlock: automatically cut out sponsor segments, self-promotions, intros, and outros.",
    "clip_start": "Optional trim start time: SS, MM:SS, or HH:MM:SS (e.g. 00:30 or 1:05:10).",
    "clip_end": "Optional trim end time: SS, MM:SS, or HH:MM:SS (e.g. 02:15). Leave empty for end of video.",
    "clear_trim": "Clear Start and End trim fields to download the full video.",
    "font_dec": "Decrease interface font size.",
    "font_inc": "Increase interface font size.",
}


SETTINGS_HINTS: dict[str, str] = {
    "sec_presets": "Presets",
    "sec_general": "Appearance & Defaults",
    "sec_network": "Network, Proxy & Speed",
    "sec_auth": "Cookies, Archive & SponsorBlock",
    "sec_naming": "File Naming & Templates",
    "sec_tools": "Dependencies & Tools",
    "hint_presets": "A preset is a named snapshot of the download settings (folder, formats, subtitles, naming, SponsorBlock...). Theme, font size, proxy and cookies are not part of it.",
    "hint_network": "Recommended: Keep Resume enabled and Retries at 10 for unstable connections.",
    "hint_ffmpeg_path": "Only needed if ffmpeg is installed somewhere the app doesn't look (it checks this path, then ./bin, then PATH). ffprobe is taken from the same folder.",
    "hint_proxy": "Routes only this app through your proxy (e.g. v2rayN/Nekoray/Clash). Leave blank for direct connection.",
    "hint_cookies": "Fixes YouTube 'Sign in to confirm you're not a bot' & age-restricted videos. Close browser if locked, or use cookies.txt.",
    "hint_archive": "Remembers downloaded video IDs so re-running a playlist skips already downloaded videos.",
    "hint_naming": "Default keeps original title (and 01 - Title for playlists). Click token buttons below to build a custom pattern.",
    "open_guide_btn": "❓ Open Full Guide (Proxy & Cookies Tutorial)",
}


def get_tooltip(key: str) -> str:
    return TOOLTIPS.get(key, "")


def get_hint(key: str) -> str:
    return SETTINGS_HINTS.get(key, "")


def get_help_dialog_content() -> dict:
    """Return title, button text, and the rich HTML tabs for the Help dialog."""
    return {
        "title": "User Guide — YT Downloader",
        "close_btn": "Close",
        "rtl": False,
        "tabs": [
            (
                "🚀 Quick Start",
                """
                <div style="line-height:1.65; font-size:13.5px;">
                <h2>Quick Start Guide</h2>
                <h3>1. Download a Single Video</h3>
                <ol>
                  <li>Copy a media URL and click <b>Paste</b>.</li>
                  <li>(Optional) Click <b>Fetch Info</b> to preview the title, cover thumbnail, duration, and exact available resolutions.</li>
                  <li>Choose a quality (or check <b>Audio Only</b> for MP3/M4A/OPUS) and click <b>Download</b>.</li>
                </ol>

                <h3>2. Download a Playlist (Interactive Checklist)</h3>
                <ol>
                  <li>Paste a playlist link and click <b>Fetch Info</b>.</li>
                  <li>The <b>Playlist Items</b> checklist appears — check/uncheck individual videos or use <b>Select All / None / Invert</b>.</li>
                  <li>You can also type ranges directly into <i>Playlist Items</i>, e.g. <code>1-5,8,12-15</code>.</li>
                  <li>Click <b>Export...</b> to save or copy URLs, numbered titles, or a full <code>.txt</code> / <code>.csv</code> list of the checked items.</li>
                </ol>

                <h3>3. Batch Import (Multiple Links)</h3>
                <p>Click <b>Batch...</b> next to the URL bar, paste multiple URLs (one per line) or load a <code>.txt</code> file, then click <b>+ Queue All</b> to download them in parallel.</p>

                <h3>4. Schedule Downloads</h3>
                <p>Use <b>Schedule...</b> before adding a download, or right-click a queued download and choose <b>Schedule...</b>. You can start once at a date/time or download only inside a repeating daily window (windows may cross midnight, such as 23:00–07:00). At the window end, scheduled downloads pause and resume in the next window. <b>Start Now</b> clears the schedule; pausing by hand stops auto-resume until you start or reschedule it. The app must stay open or minimized — schedules do not wake the computer. Playlist details show downloaded size against an estimated playlist total (~), refined as items finish.</p>
                <h3>5. Trim / Clip a Video</h3>
                <p>To download only a specific segment, enter <b>Start</b> and <b>End</b> times (e.g. <code>00:30</code> to <code>02:15</code> or <code>1:05:00</code>). Leave them blank to download the full video.</p>
                </div>
                """,
            ),
            (
                "⚙ Proxy, Cookies & Settings Guide",
                """
                <div style="line-height:1.65; font-size:13.5px;">
                <h2>Advanced Features & Settings Tutorial</h2>

                <h3>🌐 1. Proxy Setup (HTTP / SOCKS5)</h3>
                <p>Routes <b>only this application's traffic</b> through your proxy without enabling a system-wide VPN/proxy. <b>HTTP(S)</b> proxies work everywhere (Fetch Info, downloads, thumbnail preview, and automatic ffmpeg installation); <b>SOCKS5</b> proxies are supported for Fetch Info and downloads (yt-dlp), while automatic ffmpeg download requires an HTTP(S) proxy or manual installation.</p>
                <ul>
                  <li>Find the local listening port in your proxy client:
                    <ul>
                      <li><b>v2rayN:</b> usually <code>socks5://127.0.0.1:10808</code> or <code>http://127.0.0.1:10809</code></li>
                      <li><b>Nekoray / Nekobox:</b> usually <code>socks5://127.0.0.1:2080</code> or <code>http://127.0.0.1:2081</code></li>
                      <li><b>Clash / Clash Verge:</b> usually <code>http://127.0.0.1:7890</code> or <code>socks5://127.0.0.1:7890</code></li>
                    </ul>
                  </li>
                  <li>Paste the address into <b>Settings → Proxy (HTTP/SOCKS5)</b> and click <b>Save Settings</b>.</li>
                  <li>Leave the field empty for a direct connection.</li>
                </ul>

                <h3>🍪 2. Cookies Tutorial (Fix Bot Check & Age-Restricted Videos)</h3>
                <p>If YouTube shows <code>Sign in to confirm you're not a bot</code> or blocks an age-restricted video, provide your YouTube session cookies using one of two methods:</p>
                <p><b>Method A (Quick — Read from Browser):</b></p>
                <ol>
                  <li>Sign in to YouTube in your browser (e.g. Chrome or Firefox).</li>
                  <li>In <b>Settings → Cookies (Browser)</b>, select that browser.</li>
                  <li><i>Windows Note:</i> Chromium browsers (Chrome/Edge/Brave) lock their cookie database while running. If you get a permission error, either close the browser or use <b>Method B</b>.</li>
                </ol>
                <p><b>Method B (Most Reliable — cookies.txt File):</b></p>
                <ol>
                  <li>Install the <b>Get cookies.txt LOCALLY</b> extension in Chrome or Firefox.</li>
                  <li>Open <code>youtube.com</code> while signed in, click the extension icon, and click <b>Export</b> to save <code>cookies.txt</code>.</li>
                  <li>In <b>Settings → Cookies File</b>, click <b>Browse...</b> and select your <code>cookies.txt</code> file. (A cookies file overrides the browser setting.)</li>
                </ol>

                <h3>3. Custom File Naming</h3>
                <ul>
                  <li><b>Default:</b> Keeps original video titles (and <code>01 - Title</code> inside a playlist folder).</li>
                  <li><b>Prefix / Suffix:</b> Prepends or appends text to every filename (e.g. <code>[HD] </code> or <code> - @Channel</code>).</li>
                  <li><b>Custom Template:</b> Click the token chips (<code>+ Title</code>, <code>+ Channel</code>, <code>+ Date</code>, <code>+ Resolution</code>, <code>+ Playlist #</code>) and check the live <b>Preview</b>.</li>
                  <li><b>Custom Name (Main Window):</b> Quickly rename a single video without changing global settings.</li>
                </ul>

                <h3>⚡ 4. Other Power Features</h3>
                <ul>
                  <li><b>Skip Already Downloaded (Archive):</b> Saves downloaded video IDs so re-running a playlist only fetches new videos.</li>
                  <li><b>SponsorBlock:</b> Automatically removes sponsor reads, self-promotions, intros, and outros.</li>
                  <li><b>Speed Limit:</b> Cap download bandwidth in <code>KB/s</code> (e.g. <code>2048</code> = 2 MB/s; <code>0</code> = Unlimited).</li>
                </ul>
                </div>
                """,
            ),
            (
                "🛠 Troubleshooting",
                """
                <div style="line-height:1.65; font-size:13.5px;">
                <h2>Common Issues & Fixes</h2>

                <h3>1. "Sign in to confirm you're not a bot"</h3>
                <p>YouTube flagged your IP (common on VPN/proxy IPs). Configure <b>Settings → Cookies</b> using your browser or a <code>cookies.txt</code> file (see the previous tab for step-by-step instructions).</p>

                <h3>2. Missing ffmpeg / Merge or MP3 Conversion Fails</h3>
                <p>Click <b>Install ffmpeg</b> in the warning banner or inside <b>Settings → Tools</b>. The app will automatically download and extract <code>ffmpeg</code> &amp; <code>ffprobe</code> into <code>./bin</code> next to the program.</p>

                <h3>3. Downloads Drop on Unstable Connections</h3>
                <p>Ensure <b>Resume Partial Downloads</b> is checked and both <b>Retries</b> fields are set to <code>10</code> in Settings. Click <b>Retry</b> on any failed card to resume from where it stopped.</p>

                <h3>4. Sudden Extraction Errors</h3>
                <p>YouTube frequently updates its player. Click <b>Update yt-dlp</b> in the top bar, then restart the app.</p>

                <h3>5. Resetting Configuration</h3>
                <p>Click <b>Reset to Defaults</b> at the bottom-left of the <b>Settings</b> dialog, then click <b>Save Settings</b>.</p>
                </div>
                """,
            ),
        ],
    }

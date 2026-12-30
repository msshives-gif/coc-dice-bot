# A test application for checking Discord screens

Use a **second Discord application** in a private server. Keep the live service running.
Use a separate checkout on the Linux server or on Windows, and run just one test copy at a time.
Once set up, skip to [Start and stop](#start-and-stop).

This one-time setup supplies the [shared test application](adding-a-game.md#6-how-the-work-is-done)
for later games too. Use a regular private file without symbolic or hard links.
Run the games together with the universal launcher. All games in the checkout use the same empty
`.test-bot.lock` file. Leave it in place even after stopping the bot. Adding a game
needs no further token paste.
Keep `scripts/set_token.py` for live installations only.

## One-time setup

1. Create a private Discord server with two text channels, **#table** and **#lounge**.
   Use an account with **Manage Server**. Invite just your helper if you have one.
2. In the [Developer Portal](https://discord.com/developers/applications), choose **New Application**.
   Give it a distinctive name such as **Dice Screens TEST**. On **General Information**, copy its
   numeric **Application ID**. Keep this page handy. The server ID is a different number.
3. Open **Bot** in that new application. If it has no bot user, choose **Add Bot** and confirm.
   Leave **Requires OAuth2 Code Grant** off. The code uses Discord's default intents. Leave all three
   privileged switches off (Presence, Server Members and Message Content). For an owner-only invite,
   set **Installation → Install Link** to **None** and turn **Public Bot** off under **Bot**.
4. Under **OAuth2 → URL Generator**, choose **Guild Install** if asked, scopes `bot` and
   `applications.commands`, and **Send Messages**, **Embed Links** and **Use Application Commands**.
   Open the generated link, choose the private server and authorize. Use this application's link.
   The README's hosted invite adds a different bot. In both channels allow the bot **View Channel**
   and **Attach Files** for PDFs, and allow your accounts to use application commands.
5. Open a terminal in the test checkout (the folder containing `README.md`). If it has no Python
   environment yet, install Python 3.12 and run the two lines for your system.

   **Windows PowerShell**

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   **Linux server** (in your SSH session)

   ```bash
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

6. Create a private file named `.env.test` in that same folder holding exactly these three lines.
   If it already exists, open the existing one. On Windows keep the filename exactly `.env.test`
   without a `.txt` suffix.

   ```
   COC_TEST_BOT_ID=
   DISCORD_TOKEN=
   COC_DB_PATH=data/test_bot.sqlite3
   ```

   **Windows PowerShell**

   ```powershell
   notepad .env.test
   ```

   **Linux server**

   ```bash
   (umask 077 && touch .env.test)
   nano .env.test
   ```

7. Fill the first two lines after the equals signs. Save and close the editor (in nano, Ctrl+O, Enter,
   Ctrl+X). Keep the token out of chat, screenshots and terminal commands.

   | Line | What to enter |
   | --- | --- |
   | `COC_TEST_BOT_ID` | The test Application ID from step 2. Double-check the app name before copying it. |
   | `DISCORD_TOKEN` | On the **test** app's **Bot** page, use **Reset Token**, confirm and copy the new token straight into the file. |
   | `COC_DB_PATH` | `data/test_bot.sqlite3`. The launcher creates this file on the first start. |

8. For the universal test bot, create `bot.test.settings` in the checkout. Put the same numeric
   test application ID after the first equals sign. Keep the token only in the shared test file.

   ```
   BOT_APPLICATION_ID=
   BOT_LEGACY_GAME=mosh
   GAMES=coc
   ```

   The test launcher requires that legacy setting for older buttons. Choose games with
   `GAMES`, a comma-separated list. See [adding a game](adding-a-game.md#6-how-the-work-is-done)
   for test data. A checkout already set up for universal testing keeps its settings and store.

## Start and stop

1. Before starting, check the application ID and database paths in the test configuration.
   Open a fresh terminal in the test checkout. Set `BOT_TEST_BOT_ID` to the numeric ID
   from the Developer Portal in place of `TEST_ID`. Use the commands for your system.

   **Windows PowerShell**

   ```powershell
   $env:BOT_TEST_BOT_ID = 'TEST_ID'
   .\.venv\Scripts\python.exe scripts\run_test_bot.py --universal
   ```

   **Linux server**

   ```bash
   BOT_TEST_BOT_ID=TEST_ID .venv/bin/python scripts/run_test_bot.py --universal
   ```

2. Look for **Application identity verified**, the **Started** and **Failed** lists and
   **Logged in as the universal client**. In the test server use `/bot enable` to
   enable Call of Cthulhu and `/bot status` to check publication. Use `/bot channel` to choose
   it in both channels if needed. Investigate any refusal before the walkthrough. If status
   reports old commands, use the host steps below after stopping this copy.
3. Keep the terminal open. **Ctrl+C** stops this copy. Wait for the prompt before starting again.
   Leave the live service and its start commands alone.

For old commands, stop the test bot first so the launcher releases the shared
file. Keep `BOT_TEST_BOT_ID` set to the test ID and use the same `COC_ENV_FILE`
if set. In the test virtual environment run
`python scripts/global_commands.py count --installation test`. If the count is positive, check the
[cleanup precautions](code/release.md#removing-old-commands), then run
`python scripts/global_commands.py clear --installation test`. Look for **0 left**
and restart with `--universal`. Discord may still show old entries briefly.

The launcher selects `.env.test` instead of `.env`. To use another private file set `COC_ENV_FILE`
to its path in that terminal and still start with the launcher command above. Never start the bot
module directly for a test. The database checks live in the launcher. Keep custom files outside the
checkout. Clear inherited `DISCORD_TOKEN` and `COC_DB_PATH` before starting. The launcher
refuses an inherited `COC_DB_PATH` and both `data/coc_journal.sqlite3` and the archive `data/coc_bot.sqlite3`,
including links to either and, on
Windows, the same name with a trailing dot or space. Relative database paths start at the checkout root.
To protect live databases with custom names, the launcher marks each new test file in its SQLite
header. It refuses existing files without that mark. If that happens, leave the file alone and
choose an unused filename. A token for a different bot is refused before logging in, and again
after logging in, before migrations or command sync. Both checks compare with the ID you supplied.
Copying **both** the live token and live ID defeats them.

Only use `--game <key>` or the bare launcher for a different application dedicated to separate
testing. Either uploads global commands. The launcher refuses a matching universal record in
this checkout's test store and warns when local records cannot establish prior use elsewhere.
Keep the store in place across restarts.

## A 20-minute walkthrough

Start with a fresh test database and the commands visible. **P** is you, the player. **K** is a
helper or your second account in another browser. Only checks **16–21** require K to perform.
Where a check asks what K sees, you can do your half alone, but only K can confirm visibility.
Use English initially. For both PDF checks, have the [blank sheets](../README.md#sheet-pdfs)
ready outside the test checkout. Leave any already installed copies in place.

### Minutes 0–3 · Visibility and direct messages

1. [ ] P in #lounge, type `/roll` and choose the **TEST** bot. Send `expr:1d6 hidden:True`.
   Look for Discord's private-reply marker. K sees no result.
2. [ ] Repeat without `hidden`. Both clients should see the same dice and total in #lounge.
3. [ ] Open the bot's profile and choose **Message**. Universal commands are server-only.
   Check that the test bot has no old commands in the DM picker after cleanup.

### Minutes 3–10 · Forms, buttons, long sheets and files

4. [ ] Back in #lounge, run `/character create` with **Call of Cthulhu 7e**. Read each
   field title and placeholder before typing. Check that every hint fits, especially on a phone.
5. [ ] Enter **Ada**, age **31**, leave occupation blank and submit. The private draft opens
   with readable buttons. K sees no draft or change announcement.
6. [ ] Press **Roll**, confirm if asked, then **Finish unchecked**. Look for the filled values,
   a completion message and the disappearance of the finish button.
7. [ ] Run `/character list`, select **Ada** and press **Backstory**. From Backstory, turn to
   **Story, gear, weapons** and open **My story**. Paste nearly 1,500 characters ending in **END** and
   save. The editor updates.
8. [ ] Run `/character view investigator:Ada public:True`. Turn to **Story, gear, weapons** and back to
   **Sheet**. Check the last paragraph and **END**, the sheet footer and the buttons. No failed edit
   or length error should appear. K sees the page changes.
9. [ ] Run `/character pdf investigator:Ada` before installing sheets. Expect a private message
   naming the missing standard sheet and its location. Skip this check if the sheets are installed.
10. [ ] Put `standard.pdf` and `pulp.pdf` in `data/sheets/` on the test machine. Repeat the command
    without restarting. Open the private attachment and find Ada's name. If blanks are unavailable,
    mark this check untested.
11. [ ] Set `/language language:简体中文` and check a skill list for Chinese names.
    Select Ada in `/character list`. Check that **Bio** stays English and **Backstory** reads
    **背景故事**. Restore `/language language:English`.
12. [ ] Make another standard draft, **Bea**, age **31**, and press **Roll**. Run
    `/character occupation investigator:Bea occupation:Accountant`. Type a few letters and pick
    the autocomplete match. The occupation card should fit with **Take Accountant** visible.
13. [ ] Take Accountant, follow any age prompt and pick **Review** from the creation step menu.
    Leave choices and points unfinished to make a long review. Check that the skills, outstanding
    items and controls arrive together without a length refusal. Leave Bea as a draft.

### Minutes 10–17 · Announcements and the Keeper Console

14. [ ] P runs `/character select investigator:Ada`, then in #lounge
    `/character skill skill:Handgun value:70`. Pick the firearm skill from autocomplete.
    Look for one public change line naming Ada and 70, in #lounge only.
15. [ ] Run `/character view` in #table. Confirm Ada's new skill is visible privately
    and that the announcement hasn't appeared again in either channel.
16. [ ] K in #table runs `/campaign create name:Lamp` with standard 7e and
    `/keeper invite user:@P` (choose P's account). P sees the invitation in #table.
17. [ ] P runs `/campaign join investigator:Ada`. K opens `/keeper panel` and selects Ada.
    The roster changes to her detail screen. P can see the join message but cannot see the Console.
18. [ ] K presses **Adjust**, enters `-1` in MP and **Lantern** as the reason, and submits.
    Check that the private preview shows the old and new MP and a working **Confirm** button.
19. [ ] K confirms. Look for exactly one public change in #table with **by** and K's name.
    Check that #lounge is silent and the private panel reflects the change.
20. [ ] K runs `/keeper adjust investigator:Ada mp:+1 quiet:True reason:Reset`.
    K gets a private result. P sees nothing new in either channel.
21. [ ] K repeats the quiet command alternating `-1` and `+1` with a long reason (up to 200
    characters). Use about eight pairs to fill a page. Open **Ada → History** in a fresh panel.
    Look for **Older** and **Newer**, page through to **Lantern** and **Reset**, and check that
    the last line and controls fit. P still sees no quiet updates.

### Minutes 17–20 · Fight post and restart

22. [ ] P in #table runs `/check target_or_skill:Handgun shots:3`. Choose a .38 revolver
    with a three-shot option from the weapon list. Check for one public post with separate
    shot lines and damage on hits. A malfunction can stop the sequence early.
23. [ ] Open `/rolls` and check the shot entries in the private list. Run
    `/character view investigator:Ada public:True` and leave the new page buttons untouched.
24. [ ] Stop the test process with Ctrl+C and restart it with the same command. Once online,
    P presses **Backstory** on the pre-restart sheet. Expect a private **restarted** explanation
    and removal of the old buttons. Discord's “This interaction failed” is a failure.
25. [ ] Run `/character view` again and press **Backstory**. The fresh button turns the page
    once, without a restart warning. Stop the test bot with Ctrl+C.

For a failure, record the check number, device, channel, what each person saw and any Discord
error. Keep screenshots free of credentials. The [full checklist](MANUAL_TESTING.md) covers
individual game situations.

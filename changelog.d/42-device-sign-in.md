### Changed

- Users sign in with their Google account again before their first download: the bot shows a device code to enter at Google's device page, with **Continue** and **Reset** buttons, and opens each video on that user's token, falling back to the anonymous client only when YouTube refuses the signed-in one. YouTube refuses the anonymous client as a bot from datacenter addresses. Tokens are kept per Telegram user in `tokens/` under the working directory, readable only by the bot's user; keep `data/` private (#42)

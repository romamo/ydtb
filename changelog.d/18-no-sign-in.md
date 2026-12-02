### Changed

- Users are no longer asked to sign in with Google before a download: since October 2026 YouTube rejects the signed-in client, so the sign-in changed nothing, and every video is now fetched anonymously at once. A Continue or Reset button left in an old sign-in prompt answers that no sign-in is needed. Owners may delete `data/tokens/`, which is no longer read or written (#18)

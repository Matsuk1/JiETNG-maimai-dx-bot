# Reading a score screenshot

Reply to a screenshot in LINE with `ocr` for local OCR or `ai-rec` for recognition with Codex. Append `-flex` for a card. Both commands check the chart and achievement. Local OCR never switches to AI after a failed check. If correction fails, the card and `fix-rcd` command use the original OCR result.

## Who can use AI

The command dispatcher checks permissions before starting or queuing work. Aliases share the policy of their command. Configure `JIETNG_AI_REC_ALLOWED_USERS` as a comma-separated list of user IDs. Leaving it unset allows identified users. An empty string disables access for everyone. The permission check does not track usage or handle billing.

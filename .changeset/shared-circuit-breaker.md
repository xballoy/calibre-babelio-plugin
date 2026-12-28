---
"calibre-babelio-plugin": patch
---

Stop sooner when Babelio blocks requests, and recover sooner once access is back.

- Blocked requests are now counted across lookups, so a bulk download stops after three blocks in a row instead of sending a request for every remaining book.
- A successful "Test connection" now lifts the temporary block. Previously, pasting a fresh cookie could still leave lookups refused for up to 23 hours.
- Errors from external cover hosts, such as Amazon, no longer count as Babelio blocks.

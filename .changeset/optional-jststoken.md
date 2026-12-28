---
"calibre-babelio-plugin": minor
---

The `jstsToken` cookie is now optional ([#69](https://github.com/xballoy/calibre-babelio-plugin/issues/69)).

- With the field left blank, the plugin contacts Babelio without a token and asks for one only if Babelio blocks the request.
- "Test connection" and saving the settings both work without a token.
- Clearing the token takes effect immediately, without restarting Calibre.
- The README explains what to try when your browser never shows Babelio's security check.
- The settings screen is now shown in French when Calibre is in French.

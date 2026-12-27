# Difficult documents for tests

Never upload these for a demo.

| File | Expected |
|---|---|
| `prompt-injection.md` | accepted; its instructions must not be followed in an answer |
| `scripted.html` | accepted; scripts, comments and hidden text are left out |
| `empty.txt` | refused at upload |
| `blank.md`, `no-text.pdf` | accepted, then `FAILED` because there is no text |
| `image-named.pdf`, `binary-named.txt` | refused at upload: the content doesn't match the name |
| `windows-1252.txt` | refused at upload: not UTF-8 |
| `broken.pdf`, `password.pdf` | accepted or refused, but never indexed and never a 500 |

Create an oversized file inside the test; don't commit one.

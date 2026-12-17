# Third-party notices

## UE4SS v4.0.0

The unmodified official release archive is included as `vendor/UE4SS_v4.0.0.zip` so installation works without an additional download. Its license is preserved inside the archive and copied to `ue4ss/LICENSE` during installation. A readable copy is also provided as `vendor/UE4SS-LICENSE.txt`.

- Source and release: https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v4.0.0
- Archive SHA256: `251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45`
- UE4SS's license and any notices in its archive apply to that dependency; the root JJKNetLab license does not replace them.

The installer uses only the loader, runtime, configuration, SDK backend, and this project's Lua mod. Bundled sample mods are not installed or enabled.

## Development references

These repositories were consulted for reflection signatures; their contents are not bundled here:

- https://github.com/JJKCursedClashModding/JJKCC-UHT-Headers — commit `40593748f79554ca03da24628acae1a5401ec6aa`
- https://github.com/JJKCursedClashModding/UE5-Mod-Kit — commit `2acf665802b7c1ecc4de2e3cf0472b9670604663`

Their generated/stub C++ method bodies are not implementations of the shipping game's networking.

No game executable, game assets, OnlineFix binary, or authentication components are distributed by this project.

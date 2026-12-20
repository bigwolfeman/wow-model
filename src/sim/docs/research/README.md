# Research notes

How the WotLK 3.3.5a rules in `data/rules/wotlk335/` were worked out, class by class (`mage.md`, `warrior.md`,
`rogue.md`, `priest.md`, `healer_counters.md`) and for the engine (`mechanics_*.md`). Formulas cite AzerothCore, the
open-source 3.3.5a server emulator, by file and line (commit 93927ec). Builds, gear and play come from player guides
and forum posts of the time, mostly Arena Junkies (2009-2010) through web.archive.org.

The notes mention machine-readable companion files (`<class>_spells.json`, `<class>_loadout.json`,
`loadout_blocks_v2.json`). They are not published: they hold data decoded from the game client's files. Everything
the simulator uses is in `data/rules/wotlk335/`, and the numbers quoted in these notes are enough to check it.

The vanilla 1.12.1 port (Shadow Priest vs Arms Warrior, CMaNGOS Classic as referee) is specified in
[vanilla1121-shadow-arms-spec.md](vanilla1121-shadow-arms-spec.md). It cites the CMaNGOS core by file and line.

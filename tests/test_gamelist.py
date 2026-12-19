import os

import pytest

from src.core import gamelist as gl


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def test_corrupt_gamelist_is_never_overwritten(tmp_path):
    system = tmp_path / "snes"
    corrupt = "<gameList><game><path>./a.sfc</path>"  # kapanmamış XML
    _write(str(system / "gamelist.xml"), corrupt)

    with pytest.raises(gl.GamelistError):
        gl.write_game_entry(str(system), str(system / "b.sfc"), {"name": "B"})
    with pytest.raises(gl.GamelistError):
        gl.read_gamelist(str(system))

    assert (system / "gamelist.xml").read_text(encoding="utf-8") == corrupt


def test_same_stem_different_extension_are_separate(tmp_path):
    system = str(tmp_path / "psx")
    os.makedirs(system)
    gl.write_game_entry(system, os.path.join(system, "Oyun.cue"), {"name": "CUE"})
    gl.write_game_entry(system, os.path.join(system, "Oyun.bin"), {"name": "BIN"})

    idx = gl.read_gamelist(system)
    assert len(idx) == 2
    assert idx.get(os.path.join(system, "Oyun.cue"))["name"] == "CUE"
    assert idx.get(os.path.join(system, "Oyun.bin"))["name"] == "BIN"

    gl.remove_game_entries(system, [os.path.join(system, "Oyun.bin")])
    idx = gl.read_gamelist(system)
    assert len(idx) == 1
    assert idx.has(os.path.join(system, "Oyun.cue"))


def test_subfolder_rom_keeps_relative_path(tmp_path):
    system = str(tmp_path / "psx")
    rom = os.path.join(system, "FF7", "FF7.m3u")
    os.makedirs(os.path.dirname(rom))
    gl.write_game_entry(system, rom, {"name": "Final Fantasy VII"})

    idx = gl.read_gamelist(system)
    assert idx.get(rom)["path"] == "./FF7/FF7.m3u"


def test_legacy_flat_path_entry_is_updated_not_duplicated(tmp_path):
    system = tmp_path / "psx"
    _write(str(system / "gamelist.xml"),
           "<gameList><game><path>./FF7.m3u</path><name>Eski</name></game></gameList>")
    rom = str(system / "FF7" / "FF7.m3u")

    gl.write_game_entry(str(system), rom, {"name": "Yeni"})
    idx = gl.read_gamelist(str(system))
    assert len(idx) == 1
    assert idx.get(rom)["name"] == "Yeni"
    assert idx.get(rom)["path"] == "./FF7/FF7.m3u"


def test_backup_is_created_and_no_temp_files_left(tmp_path):
    system = str(tmp_path / "nes")
    os.makedirs(system)
    gl.write_game_entry(system, os.path.join(system, "a.nes"), {"name": "A"})
    gl.write_game_entry(system, os.path.join(system, "b.nes"), {"name": "B"})

    files = sorted(os.listdir(system))
    assert files == ["gamelist.xml", "gamelist.xml.bak"]


def test_clear_empty_removes_field(tmp_path):
    system = str(tmp_path / "nes")
    os.makedirs(system)
    rom = os.path.join(system, "a.nes")
    gl.write_game_entry(system, rom, {"name": "A", "genre": "Aksiyon"})
    gl.write_game_entry(system, rom, {"name": "A", "genre": ""}, clear_empty=True)
    assert gl.read_gamelist(system).get(rom)["genre"] == ""


def test_shared_media_not_returned_for_deletion(tmp_path):
    system = tmp_path / "psx"
    _write(str(system / "gamelist.xml"), """<gameList>
      <game><path>./Oyun.cue</path><image>./images/Oyun.jpg</image></game>
      <game><path>./Oyun.bin</path><image>./images/Oyun.jpg</image>
            <video>./videos/Oyun.mp4</video></game>
      <game><path>./Kotu.sfc</path><image>../../etc/passwd</image></game>
    </gameList>""")
    media = gl.remove_game_entries(str(system), [str(system / "Oyun.bin"), str(system / "Kotu.sfc")])
    assert media == [os.path.join(str(system), "videos", "Oyun.mp4")]
